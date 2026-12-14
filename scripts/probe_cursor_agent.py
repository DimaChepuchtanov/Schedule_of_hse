"""Ask a Cursor agent to amend the OR-Tools week using the same notes as GigaChat."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

DEFAULT_INPUT = ROOT / "test_data" / "first_course_september_2025_week1_reference_input.json"
DEFAULT_SCHEDULE = ROOT / "solved_schedule_week_1.json"
DEFAULT_REQUEST = ROOT / "cursor_amend_request.json"
DEFAULT_CHANGES = ROOT / "cursor_week1_amend_changes.json"
DEFAULT_OUTPUT = ROOT / "cursor_week1_amend_result.json"


def _load_dotenv() -> None:
    env_path = ROOT / ".env"
    if not env_path.is_file():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = value


def _patch_windows_bridge_discovery() -> None:
    """cursor-sdk uses select() on the bridge stderr pipe; that is not a socket on Windows."""
    if sys.platform != "win32":
        return
    import cursor_sdk._bridge as bridge
    from cursor_sdk._bridge_stderr import StderrLines
    from cursor_sdk.errors import CursorSDKError

    def _read_discovery(process: Any, timeout: float, lines: Any = None) -> Mapping[str, Any]:
        if process.stderr is None:
            raise CursorSDKError("Bridge process stderr is unavailable")
        buffered = lines if lines is not None else StderrLines()
        stderr_fd = process.stderr.fileno()
        try:
            os.set_blocking(stderr_fd, False)
        except (AttributeError, OSError):
            pass
        deadline = time.monotonic() + timeout
        stderr_lines: list[str] = []

        def drain_available() -> Mapping[str, Any] | None:
            while True:
                try:
                    chunk = os.read(stderr_fd, 8192)
                except BlockingIOError:
                    return None
                except OSError:
                    return None
                if not chunk:
                    last = buffered.finish()
                    if last is not None:
                        stderr_lines.append(last)
                        return bridge.parse_discovery_line(last)
                    return None
                buffered.feed(chunk)
                while (line := buffered.pop_line()) is not None:
                    stderr_lines.append(line)
                    discovery = bridge.parse_discovery_line(line)
                    if discovery is not None:
                        return discovery

        while time.monotonic() < deadline:
            discovery = drain_available()
            if discovery is not None:
                return discovery
            exit_code = process.poll()
            if exit_code is not None:
                discovery = drain_available()
                if discovery is not None:
                    return discovery
                raise CursorSDKError(
                    f"Bridge exited before discovery with status {exit_code}: "
                    + "".join(stderr_lines)
                    + (buffered.finish() or "")
                )
            time.sleep(0.05)
        raise CursorSDKError("Timed out waiting for bridge discovery")

    bridge._read_discovery = _read_discovery


def _amend_prompt(request_path: Path, changes_path: Path, note_count: int) -> str:
    from generation.prompts import AMENDMENT_SYSTEM_PROMPT

    return (
        f"{AMENDMENT_SYSTEM_PROMPT}\n\n"
        f"Это тот же шаг, что probe_gigachat_amend_week: OR-Tools уже собрал неделю, "
        f"ты правишь её по {note_count} сырым notes.\n"
        f"Прочитай {request_path.name}: там week_grid, notes, computer_rooms, allowed_dates.\n"
        f"Не читай и не комментируй gigachat_week1_amend_result.json — это чужой прогон.\n"
        f"Запиши ответ в {changes_path.name} одним JSON-объектом "
        f'{{"changes":[...],"unscheduled":[]}}. Больше файлы не меняй, Python не пиши, '
        f"солвер не запускай."
    )


def _run_agent(prompt: str, model: str, api_key: str) -> Any:
    from cursor_sdk import Agent, AgentOptions, CursorAgentError, LocalAgentOptions

    _patch_windows_bridge_discovery()
    try:
        return Agent.prompt(
            prompt,
            AgentOptions(
                api_key=api_key,
                model=model,
                local=LocalAgentOptions(cwd=str(ROOT)),
            ),
        )
    except CursorAgentError as error:
        print(f"Агент не стартовал: {error}", file=sys.stderr)
        raise SystemExit(1) from error


def _apply_changes(
    changes_path: Path,
    output_path: Path,
    metadata: dict[str, Any],
    dataset: dict[str, Any],
    assignments: list[dict[str, Any]],
    model: str,
    agent_text: str,
) -> int:
    from generation.exceptions import GenerationError
    from generation.parsing import extract_json, normalize_amendment_payload
    from generation.reference_week import apply_safe_amendments, validate_reference_week_response

    raw_text = changes_path.read_text(encoding="utf-8") if changes_path.is_file() else agent_text
    raw_payload: dict[str, Any] = {
        "provider": "cursor",
        "model": model,
        "raw_reply": raw_text,
        "agent_result": agent_text,
    }
    try:
        parsed = extract_json(raw_text)
        normalized = normalize_amendment_payload(parsed)
        changes = normalized["changes"]
        unscheduled = list(normalized["unscheduled"])
        applied = apply_safe_amendments(metadata, dataset, assignments, changes)
        validation = validate_reference_week_response(
            dataset,
            metadata,
            {"assignments": applied["assignments"], "unscheduled": unscheduled},
            room_overrides=applied["room_overrides"],
            check_notes=False,
        )
    except (GenerationError, KeyError, TypeError, ValueError, OSError) as error:
        raw_payload["parse_error"] = str(error)
        output_path.write_text(
            json.dumps(raw_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        print(f"{error} Saved raw reply: {output_path}", file=sys.stderr)
        return 1

    output = {
        **raw_payload,
        "changes": changes,
        "accepted_changes": applied["accepted_changes"],
        "rejected_changes": applied["rejected_changes"],
        "unscheduled": unscheduled,
        "assignments": applied["assignments"],
        "validation": validation,
    }
    output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"Model changes: {len(changes)}; accepted: {len(applied['accepted_changes'])}; "
        f"rejected: {len(applied['rejected_changes'])}; unscheduled: {len(unscheduled)}."
    )
    print(f"Validation: {'OK' if validation['valid'] else 'FAILED'}")
    for issue in validation["issues"][:10]:
        print(f"  {issue}", file=sys.stderr)
    print(f"Saved result: {output_path}")
    return 0 if validation["valid"] else 2


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Ask Cursor to apply extra Ограничения to an OR-Tools week."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--schedule", type=Path, default=DEFAULT_SCHEDULE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--model", default="composer-2.5")
    parser.add_argument(
        "--prompt",
        default=None,
        help="Произвольный текст вместо правки расписания.",
    )
    args = parser.parse_args()
    _load_dotenv()
    api_key = os.environ.get("CURSOR_API_KEY", "").strip()
    if not api_key:
        print(
            "Задайте CURSOR_API_KEY в .env "
            "(https://cursor.com/dashboard/integrations).",
            file=sys.stderr,
        )
        return 1

    try:
        import cursor_sdk  # noqa: F401
    except ImportError:
        print(
            "Пакет cursor-sdk не установлен. Выполните:\n  uv sync --all-groups",
            file=sys.stderr,
        )
        return 1

    if args.prompt:
        result = _run_agent(args.prompt, args.model, api_key)
        print(result.status)
        if getattr(result, "result", None):
            print(result.result)
        return 0 if result.status == "finished" else 2

    from generation.exceptions import GenerationError
    from generation.reference_week import (
        assignments_from_solver_result,
        build_amendment_request,
        load_reference_week,
    )

    if not args.schedule.is_file():
        print(f"Нет {args.schedule}. Сначала solve_week_schedule.py или --schedule.", file=sys.stderr)
        return 1
    metadata, dataset = load_reference_week(args.input)
    solver_result = json.loads(args.schedule.read_text(encoding="utf-8"))
    assignments = assignments_from_solver_result(solver_result)
    request = build_amendment_request(metadata, dataset, assignments)
    DEFAULT_REQUEST.write_text(
        json.dumps(request, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if DEFAULT_CHANGES.exists():
        DEFAULT_CHANGES.unlink()
    print(f"Sending week grid and {len(request['notes'])} raw notes to Cursor {args.model}.")
    result = _run_agent(
        _amend_prompt(DEFAULT_REQUEST, DEFAULT_CHANGES, len(request["notes"])),
        args.model,
        api_key,
    )
    print(result.status)
    if result.status != "finished":
        if getattr(result, "result", None):
            print(result.result)
        return 2
    try:
        return _apply_changes(
            DEFAULT_CHANGES,
            args.output,
            metadata,
            dataset,
            assignments,
            args.model,
            str(getattr(result, "result", "") or ""),
        )
    except GenerationError as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
