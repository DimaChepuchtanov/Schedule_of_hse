from __future__ import annotations

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from generation.exceptions import GenerationError  # noqa: E402
from generation.solver import solve_schedule  # noqa: E402

DEFAULT_INPUT = ROOT / "test_data" / "first_course_september_2025_input.json"
DEFAULT_OUTPUT = ROOT / "solved_schedule_week_1.json"


def _read_payload(input_path: Path, week_start: date, week_end: date) -> dict[str, Any]:
    try:
        data = json.loads(input_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise GenerationError(f"Could not read input JSON: {error}") from error

    metadata = data.get("metadata")
    dataset = data.get("dataset")
    if not isinstance(metadata, dict) or not isinstance(dataset, dict):
        raise GenerationError('Input JSON must contain "metadata" and "dataset" objects.')
    module_start = date.fromisoformat(metadata["module_start"])
    module_monday = module_start - timedelta(days=module_start.weekday())
    week_number = ((week_start - module_monday).days // 7) + 1
    dataset["week_rules"] = metadata.get("week_rules", [])
    return {
        **dataset,
        "week": {
            "start": week_start.isoformat(),
            "end": week_end.isoformat(),
            "number": week_number,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build a one-week timetable using OR-Tools CP-SAT."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--week-start", type=date.fromisoformat)
    parser.add_argument("--week-end", type=date.fromisoformat)
    parser.add_argument("--max-time-seconds", type=int, default=60)
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()

    try:
        raw = json.loads(args.input.read_text(encoding="utf-8"))
        period = raw["metadata"]["reference_period"]
        start = args.week_start or date.fromisoformat(period["start"])
        end = args.week_end or min(
            start + timedelta(days=6),
            date.fromisoformat(period["end"]),
        )
        if end < start or (end - start).days > 6:
            raise GenerationError("The selected dates must fit within one calendar week.")
        payload = _read_payload(args.input, start, end)
        result = solve_schedule(
            payload,
            max_time_seconds=args.max_time_seconds,
            workers=args.workers,
        )
        output = {
            "solver": "ortools-cp-sat",
            "week": payload["week"],
            **result,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(output, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except (GenerationError, KeyError, TypeError, ValueError, OSError) as error:
        print(f"Generation failed: {error}", file=sys.stderr)
        return 1

    summary = result["summary"]
    print(f"Solver status: {result['status']}")
    print(
        f"Placed {summary['lesson_periods_scheduled']}/"
        f"{summary['lesson_periods_requested']} lesson periods; "
        f"{summary['lesson_periods_unscheduled']} remain."
    )
    print(f"Saved schedule: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
