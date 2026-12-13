from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from generation.catalog import resolve_model
from generation.exceptions import GenerationError
from generation.parsing import extract_json
from generation.providers import ChatClient
from generation.reference_week import (
    build_reference_week_messages,
    load_reference_week,
    validate_reference_week_response,
)
from project_manage.settings.config import Config

ROOT = Path(__file__).resolve().parents[4]
DEFAULT_INPUT = ROOT / "test_data" / "first_course_september_2025_week1_reference_input.json"
DEFAULT_OUTPUT = ROOT / "gigachat_week1_reference_result.json"


class Command(BaseCommand):
    help = "Test a GigaChat model on the real reference-week lesson blocks."

    def add_arguments(self, parser):
        parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
        parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
        parser.add_argument(
            "--model",
            default=Config.GENERATION_MODEL or "gigachat:GigaChat-2-Max",
            help="GigaChat model key, for example gigachat:GigaChat-2-Pro.",
        )

    def handle(self, *args, **options):
        try:
            spec = resolve_model(options["model"])
            if spec.provider != "gigachat":
                raise GenerationError("This command accepts only gigachat:<model>.")
            if not Config.GIGACHAT_API_KEY:
                raise GenerationError("Set GIGACHAT_API_KEY in .env.")

            metadata, dataset = load_reference_week(options["input"])
            messages = build_reference_week_messages(metadata, dataset)
            self.stdout.write(
                f"Sending {len(dataset['lesson_blocks'])} blocks / "
                f"{sum(len(block['components']) for block in dataset['lesson_blocks'])} "
                f"components to {spec.key}."
            )
            reply = ChatClient(timeout_seconds=240).complete(spec, messages, max_tokens=8192)
            response = extract_json(reply.text)
            validation = validate_reference_week_response(dataset, metadata, response)
            week = metadata["reference_period"]
            output: dict[str, Any] = {
                "provider": spec.provider,
                "model": spec.key,
                "upstream_model": reply.model,
                "week": {
                    "start": week["start"],
                    "end": week["end"],
                    "number": metadata.get("module_week_number", 1),
                },
                "usage": reply.usage,
                "validation": validation,
                "assignments": response["assignments"],
                "unscheduled": response["unscheduled"],
            }
            output_path = options["output"]
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(
                json.dumps(output, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except (GenerationError, KeyError, TypeError, OSError) as error:
            raise CommandError(str(error)) from error

        summary = validation["summary"]
        self.stdout.write(
            f"Blocks: {summary['blocks_scheduled']}/{summary['blocks_requested']} scheduled, "
            f"{summary['blocks_unscheduled']} unscheduled; "
            f"components: {summary['components_scheduled']}/"
            f"{summary['components_requested']}; group slots: "
            f"{summary['group_periods_scheduled']}/{summary['group_periods_requested']}."
        )
        self.stdout.write(f"Validation: {'OK' if validation['valid'] else 'FAILED'}")
        for issue in validation["issues"][:10]:
            self.stderr.write(f"  {issue}")
        self.stdout.write(f"Saved result: {options['output']}")
        if not validation["valid"]:
            raise CommandError(
                "Model result is incomplete or has conflicts; inspect the saved result."
            )
