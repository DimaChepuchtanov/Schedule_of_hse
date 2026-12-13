from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from generation.catalog import resolve_model
from generation.exceptions import GenerationError
from generation.parsing import extract_json, normalize_amendment_payload
from generation.providers import ChatClient
from generation.reference_week import (
    apply_safe_amendments,
    assignments_from_solver_result,
    build_amendment_messages,
    build_amendment_request,
    load_reference_week,
    validate_reference_week_response,
)
from generation.solver import solve_schedule
from project_manage.settings.config import Config

ROOT = Path(__file__).resolve().parents[4]
DEFAULT_INPUT = ROOT / "test_data" / "first_course_september_2025_week1_reference_input.json"
DEFAULT_SCHEDULE = ROOT / "solved_schedule_week_1.json"
DEFAULT_OUTPUT = ROOT / "gigachat_week1_amend_result.json"


class Command(BaseCommand):
    help = "Ask GigaChat to apply extra Ограничения to an OR-Tools week."

    def add_arguments(self, parser):
        parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
        parser.add_argument("--schedule", type=Path, default=DEFAULT_SCHEDULE)
        parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
        parser.add_argument(
            "--model",
            default=Config.GENERATION_MODEL or "gigachat:GigaChat-2-Max",
        )
        parser.add_argument(
            "--solve",
            action="store_true",
            help="Run OR-Tools first when --schedule does not exist.",
        )

    def handle(self, *args, **options):
        try:
            spec = resolve_model(options["model"])
            if spec.provider != "gigachat":
                raise GenerationError("This command accepts only gigachat:<model>.")
            if not Config.GIGACHAT_API_KEY:
                raise GenerationError("Set GIGACHAT_API_KEY in .env.")

            metadata, dataset = load_reference_week(options["input"])
            solver_result = self._load_or_solve(
                options["schedule"], metadata, dataset, options["solve"]
            )
            assignments = assignments_from_solver_result(solver_result)
            request = build_amendment_request(metadata, dataset, assignments)
            messages = build_amendment_messages(metadata, dataset, assignments)
            self.stdout.write(
                f"Sending week grid and {len(request['notes'])} raw notes to {spec.key}."
            )
            reply = ChatClient(timeout_seconds=240).complete(spec, messages, max_tokens=8192)
            raw_payload: dict[str, Any] = {
                "provider": spec.provider,
                "model": spec.key,
                "upstream_model": reply.model,
                "usage": reply.usage,
                "raw_reply": reply.text,
            }
            try:
                parsed = extract_json(reply.text)
                normalized = normalize_amendment_payload(parsed)
                changes = normalized["changes"]
                unscheduled = list(normalized["unscheduled"])
                applied = apply_safe_amendments(metadata, dataset, assignments, changes)
                updated = applied["assignments"]
                room_overrides = applied["room_overrides"]
                validation = validate_reference_week_response(
                    dataset,
                    metadata,
                    {"assignments": updated, "unscheduled": unscheduled},
                    room_overrides=room_overrides,
                    check_notes=False,
                )
            except (GenerationError, KeyError, TypeError, ValueError) as error:
                raw_payload["parse_error"] = str(error)
                options["output"].write_text(
                    json.dumps(raw_payload, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                raise GenerationError(f"{error} Saved raw reply: {options['output']}") from error
            output: dict[str, Any] = {
                **raw_payload,
                "changes": changes,
                "accepted_changes": applied["accepted_changes"],
                "rejected_changes": applied["rejected_changes"],
                "unscheduled": unscheduled,
                "assignments": updated,
                "validation": validation,
            }
            options["output"].write_text(
                json.dumps(output, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except (GenerationError, KeyError, TypeError, OSError, ValueError) as error:
            raise CommandError(str(error)) from error

        self.stdout.write(
            f"Model changes: {len(changes)}; accepted: {len(applied['accepted_changes'])}; "
            f"rejected: {len(applied['rejected_changes'])}; unscheduled: {len(unscheduled)}."
        )
        self.stdout.write(f"Validation: {'OK' if validation['valid'] else 'FAILED'}")
        for issue in validation["issues"][:10]:
            self.stderr.write(f"  {issue}")
        self.stdout.write(f"Saved result: {options['output']}")
        if not validation["valid"]:
            raise CommandError(
                "Amended result is incomplete or has conflicts; inspect the saved result."
            )

    def _load_or_solve(
        self,
        schedule_path: Path,
        metadata: dict[str, Any],
        dataset: dict[str, Any],
        solve: bool,
    ) -> dict[str, Any]:
        if schedule_path.exists():
            return json.loads(schedule_path.read_text(encoding="utf-8"))
        if not solve:
            raise GenerationError(
                f"Solver result not found: {schedule_path}. "
                "Run scripts/solve_week_schedule.py first or pass --solve."
            )
        week = metadata["reference_period"]
        payload = {
            **dataset,
            "week": {
                "start": week["start"],
                "end": week["end"],
                "number": metadata.get("module_week_number", 1),
            },
        }
        self.stdout.write("Solver file missing; running OR-Tools CP-SAT...")
        result = solve_schedule(payload)
        schedule_path.write_text(
            json.dumps(
                {"solver": "ortools-cp-sat", "week": payload["week"], **result},
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        self.stdout.write(f"Saved solver result: {schedule_path}")
        return result
