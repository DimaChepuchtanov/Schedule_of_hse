from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import date, timedelta
from json import JSONDecoder
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODELS = (
    "google/gemma-4-31b-it:free",
    "nvidia/nemotron-3.5-lightning:free",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
)
REQUEST_TIMEOUT_SECONDS = 180
PROGRESS_INTERVAL_SECONDS = 15
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "test_data" / "first_course_september_2025_input.json"
DEFAULT_OUTPUT = ROOT / "generated_schedule_september_2025.json"

SYSTEM_PROMPT = """
You are a university timetable scheduler. Return exactly one JSON object with only
"entries" and "unscheduled" arrays. Do not return markdown or explanatory text.

This request covers exactly the week in the input. It is independent: you have no
memory of other requests, and no later request will receive your unplaced work.
Never defer work to another week or say it will be scheduled in a later call.

Interpret the supplied data as follows:
- Study-plan "Часы" are weekly academic hours. One timetable entry is one period of
  2 academic hours; required periods = Часы / 2.
- Teacher "Лекции, часы" and "Семинары, часы" are weekly academic-hour budgets for
  that teacher, subject, direction and course. A period uses 2 hours of the matching
  budget. Budgets are shared across groups; they are not a separate allowance per group.
- If "Для кого" is "Каждая группа", create the required periods separately for every
  group with the same direction and course. Do not combine those groups into one class.
- If "Для кого" explicitly lists group codes, only those groups attend; they may share
  a period together.
- "week.number" is the module week number, not a calendar week number. Apply each
  week_rule only to its exact group and subject, starting at first_module_week.
- Use only exact names and codes from the supplied data. Every groups array must contain
  canonical group codes, never labels such as "Каждая группа" or comma-joined codes.

Hard constraints:
- Schedule only dates from week.start through week.end, Monday through Saturday.
- A group, teacher, or room cannot appear in two entries at the same date and period.
- Use a teacher with matching subject, direction, course and lesson type, and do not
  exceed that teacher's matching weekly workload budget.
- Respect explicit teacher weekday restrictions in "Ограничения".
- Use only active rooms from the room catalog. Room capacity must fit the sum of the
  enrolled students in all groups in that entry. Respect explicit room requirements;
  never invent an unavailable room type or an online-format constraint.
- Do not schedule a group-subject pair before its week_rule starts.
- Never invent groups, subjects, teachers, rooms, slots, dates, or constraints.

Schedule every required period that fits in this week's supplied dates. For anything
that cannot be placed, report the exact remaining academic hours in "unscheduled";
hours_left must be a positive even integer and applies to each listed group. Do not
silently omit demand, and do not move unplaced work outside this request's dates.
Give a short reason supported by the input (for example, no eligible room or no free
slot). If the data does not establish a reason, say that the reason is undetermined.

Each entry must contain exactly these fields:
date (YYYY-MM-DD), period (integer from time_slots), groups (array of canonical group
codes), subject, lesson_type, teacher_code, teacher, building, and room.
Each unscheduled item must contain: subject, lesson_type, groups (array of canonical
group codes), hours_left (academic hours), and reason.
""".strip()


class GenerationError(Exception):
    pass


def _extract_json(text: str) -> dict[str, Any]:
    blob = text.strip()
    if blob.startswith("```"):
        blob = blob.strip("`").strip()
        if blob[:4].casefold() == "json":
            blob = blob[4:].strip()
    decoder = JSONDecoder()
    for index, character in enumerate(blob):
        if character == "{":
            try:
                value, _end = decoder.raw_decode(blob[index:])
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                return value
    raise GenerationError("The model response did not contain a JSON object.")


def _validate_schedule(
    schedule: dict[str, Any],
    start: date,
    end: date,
    dataset: dict[str, Any],
    week_number: int,
) -> None:
    if set(schedule) != {"entries", "unscheduled"}:
        raise GenerationError('The model response must contain only "entries" and "unscheduled".')
    for field in ("entries", "unscheduled"):
        if not isinstance(schedule.get(field), list):
            raise GenerationError(f'The model response must contain a "{field}" array.')

    groups_by_code = {
        str(row["Код группы"]): row
        for row in dataset["groups"]
        if row.get("Код группы")
    }
    periods = {int(row["number"]) for row in dataset["time_slots"]}
    rooms = {
        (str(row["building"]), str(row["number"])): row
        for row in dataset["rooms"]
        if row.get("is_active")
    }
    required_periods: Counter[tuple[str, str, str]] = Counter()
    teacher_candidates: dict[tuple[str, str, str], set[tuple[str, str]]] = {}
    room_requirements: dict[tuple[str, str, str], str] = {}
    week_rules = dataset.get("week_rules", [])
    for row in dataset["study_plan"]:
        audience = str(row.get("Для кого") or "").strip()
        if audience == "Каждая группа":
            targets = [
                code
                for code, group in groups_by_code.items()
                if str(group.get("Направление")) == str(row.get("Направление"))
                and str(group.get("Курс")) == str(row.get("Курс"))
            ]
        else:
            targets = [code.strip() for code in audience.split(",") if code.strip()]
        subject = str(row.get("Предмет") or "").strip()
        lesson_type = str(row.get("Вид занятия") or "").strip()
        hours = int(row.get("Часы") or 0)
        if hours < 0 or hours % 2:
            raise GenerationError(
                f'Study-plan hours for "{subject}" must be a non-negative even number.'
            )
        if hours == 0:
            continue
        for code in targets:
            if code not in groups_by_code:
                raise GenerationError(
                    f'Study plan for "{subject}" references unknown group "{code}".'
                )
            if any(
                str(rule.get("group")) == code
                and str(rule.get("subject")) == subject
                and week_number < int(rule.get("first_module_week", 1))
                for rule in week_rules
            ):
                continue
            key = (code, subject, lesson_type)
            required_periods[key] += hours // 2
            room_requirements[key] = str(row.get("Требования к аудитории") or "").casefold()
            group = groups_by_code.get(code)
            for teacher_row in dataset["workload"]:
                if (
                    str(teacher_row.get("Предмет")) != subject
                    or str(teacher_row.get("Направление")) != str(group.get("Направление"))
                    or str(teacher_row.get("Курс")) != str(group.get("Курс"))
                ):
                    continue
                lesson_label = lesson_type.casefold()
                hours_field = (
                    "Лекции, часы"
                    if "лекц" in lesson_label
                    else "Семинары, часы"
                    if "семинар" in lesson_label
                    else None
                )
                if hours_field is None or int(teacher_row.get(hours_field, 0) or 0) <= 0:
                    continue
                teacher_candidates.setdefault(key, set()).add(
                    (
                        str(teacher_row.get("Код преподавателя") or ""),
                        str(teacher_row.get("Преподаватель") or ""),
                    )
                )

    conflicts: set[tuple[str, int, str, str]] = set()
    placed_periods: Counter[tuple[str, str, str]] = Counter()
    required_periods_pending: Counter[tuple[str, str, str]] = Counter()
    teacher_hours: Counter[tuple[str, str, str, str, str]] = Counter()
    teacher_budgets: dict[tuple[str, str, str, str, str], int] = {}
    unavailable_days: dict[str, set[int]] = {}
    weekdays = {
        "понедельник": 0,
        "monday": 0,
        "вторник": 1,
        "tuesday": 1,
        "среда": 2,
        "wednesday": 2,
        "четверг": 3,
        "thursday": 3,
        "пятница": 4,
        "friday": 4,
        "суббота": 5,
        "saturday": 5,
        "воскресенье": 6,
        "sunday": 6,
    }
    for row in dataset["workload"]:
        teacher_code = str(row.get("Код преподавателя") or "")
        restriction = str(row.get("Ограничения") or "").strip().casefold()
        if restriction in weekdays:
            unavailable_days.setdefault(teacher_code, set()).add(weekdays[restriction])
        for lesson_type, hours_field in (
            ("lecture", "Лекции, часы"),
            ("seminar", "Семинары, часы"),
        ):
            budget_key = (
                teacher_code,
                str(row.get("Предмет") or ""),
                str(row.get("Направление") or ""),
                str(row.get("Курс") or ""),
                lesson_type,
            )
            teacher_budgets[budget_key] = int(row.get(hours_field, 0) or 0)

    for index, entry in enumerate(schedule["entries"], start=1):
        if not isinstance(entry, dict):
            raise GenerationError(f"entries[{index}] must be an object.")
        try:
            lesson_date = date.fromisoformat(str(entry["date"]))
        except (KeyError, ValueError) as error:
            raise GenerationError(f"entries[{index}] has an invalid date.") from error
        if lesson_date < start or lesson_date > end or lesson_date.weekday() == 6:
            raise GenerationError(
                f"entries[{index}] is outside the requested Monday-Saturday date range."
            )
        missing = {
            "period",
            "groups",
            "subject",
            "lesson_type",
            "teacher_code",
            "teacher",
            "building",
            "room",
        } - entry.keys()
        if missing:
            raise GenerationError(
                f"entries[{index}] is missing fields: {', '.join(sorted(missing))}."
            )
        entry_fields = {
            "date",
            "period",
            "groups",
            "subject",
            "lesson_type",
            "teacher_code",
            "teacher",
            "building",
            "room",
        }
        if set(entry) != entry_fields:
            raise GenerationError(f"entries[{index}] contains unexpected fields.")
        if type(entry["period"]) is not int or entry["period"] not in periods:
            raise GenerationError(f"entries[{index}] uses an unknown period.")
        lesson_groups = entry["groups"]
        if (
            not isinstance(lesson_groups, list)
            or not lesson_groups
            or any(
                not isinstance(code, str) or code not in groups_by_code
                for code in lesson_groups
            )
            or len(set(lesson_groups)) != len(lesson_groups)
        ):
            raise GenerationError(f"entries[{index}].groups must contain canonical group codes.")

        subject = str(entry["subject"])
        lesson_type = str(entry["lesson_type"])
        keys = [(code, subject, lesson_type) for code in lesson_groups]
        if any(key not in required_periods for key in keys):
            raise GenerationError(f"entries[{index}] does not match the study plan.")
        allowed_teachers = [
            teacher_candidates.get(key, set())
            for key in keys
        ]
        if not allowed_teachers or any(not options for options in allowed_teachers):
            raise GenerationError(f"entries[{index}] has no matching teacher workload.")
        common_teachers = set.intersection(*allowed_teachers)
        if (str(entry["teacher_code"]), str(entry["teacher"])) not in common_teachers:
            raise GenerationError(f"entries[{index}] uses a teacher outside the matching workload.")

        room_key = (str(entry["building"]), str(entry["room"]))
        room = rooms.get(room_key)
        if room is None:
            raise GenerationError(f"entries[{index}] uses an unknown or inactive room.")
        capacity = sum(int(groups_by_code[code].get("Численность") or 0) for code in lesson_groups)
        if int(room.get("capacity") or 0) < capacity:
            raise GenerationError(f"entries[{index}] exceeds the room capacity.")
        if any("компьют" in room_requirements.get(key, "") for key in keys):
            if "компьют" not in str(room.get("room_type") or "").casefold():
                raise GenerationError(f"entries[{index}] does not use a required computer room.")

        teacher_code = str(entry["teacher_code"])
        if lesson_date.weekday() in unavailable_days.get(teacher_code, set()):
            raise GenerationError(
                f"entries[{index}] schedules a teacher on an unavailable weekday."
            )
        lesson_kind = "lecture" if "лекц" in lesson_type.casefold() else "seminar"
        budget_keys = set()
        for code in lesson_groups:
            group = groups_by_code[code]
            budget_keys.add(
                (
                    teacher_code,
                    subject,
                    str(group.get("Направление") or ""),
                    str(group.get("Курс") or ""),
                    lesson_kind,
                )
            )
            placed_periods[(code, subject, lesson_type)] += 1
        for budget_key in budget_keys:
            teacher_hours[budget_key] += 2

        slot = (entry["date"], entry["period"])
        resources = [
            *(("group", code) for code in lesson_groups),
            ("teacher", str(entry["teacher_code"])),
            ("room", f"{room_key[0]}:{room_key[1]}"),
        ]
        for resource_type, resource in resources:
            conflict = (slot[0], slot[1], resource_type, resource)
            if conflict in conflicts:
                raise GenerationError(
                    f"entries[{index}] conflicts with another assignment for "
                    f"{resource_type} {resource}."
                )
            conflicts.add(conflict)

    for index, item in enumerate(schedule["unscheduled"], start=1):
        if not isinstance(item, dict):
            raise GenerationError(f"unscheduled[{index}] must be an object.")
        missing = {"subject", "lesson_type", "groups", "hours_left", "reason"} - item.keys()
        if missing:
            raise GenerationError(
                f"unscheduled[{index}] is missing fields: {', '.join(sorted(missing))}."
            )
        if set(item) != {"subject", "lesson_type", "groups", "hours_left", "reason"}:
            raise GenerationError(f"unscheduled[{index}] contains unexpected fields.")
        item_groups = item["groups"]
        hours_left = item["hours_left"]
        if (
            not isinstance(item_groups, list)
            or not item_groups
            or any(not isinstance(code, str) or code not in groups_by_code for code in item_groups)
        ):
            raise GenerationError(
                f"unscheduled[{index}].groups must contain canonical group codes."
            )
        if (
            isinstance(hours_left, bool)
            or not isinstance(hours_left, int)
            or hours_left <= 0
            or hours_left % 2
        ):
            raise GenerationError(
                f"unscheduled[{index}].hours_left must be a positive even integer."
            )
        if any(
            (code, str(item["subject"]), str(item["lesson_type"]))
            not in required_periods
            for code in item_groups
        ):
            raise GenerationError(f"unscheduled[{index}] does not match the study plan.")
        if (
            len(set(item_groups)) != len(item_groups)
            or not isinstance(item["reason"], str)
            or not item["reason"].strip()
        ):
            raise GenerationError(
                f"unscheduled[{index}] must have unique groups and a non-empty reason."
            )
        for code in item_groups:
            key = (code, str(item["subject"]), str(item["lesson_type"]))
            required_periods_pending[key] += hours_left // 2

    for budget_key, used_hours in teacher_hours.items():
        if used_hours > teacher_budgets.get(budget_key, 0):
            raise GenerationError(
                f"Teacher {budget_key[0]} exceeds the weekly workload budget "
                f"for {budget_key[1]}."
            )
    for key, required in required_periods.items():
        accounted = placed_periods[key] + required_periods_pending[key]
        if accounted != required:
            raise GenerationError(
                f"Weekly demand mismatch for group {key[0]}, subject {key[1]}: "
                f"expected {required} periods, got {accounted}."
            )


def _load_input(path: Path) -> tuple[dict[str, Any], date, date, date]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise GenerationError(f"Could not read input JSON: {error}") from error

    metadata = data.get("metadata")
    if not isinstance(metadata, dict):
        raise GenerationError('Input JSON must have a "metadata" object.')
    period = metadata.get("reference_period")
    if not isinstance(period, dict):
        raise GenerationError('metadata must contain "reference_period".')
    try:
        start = date.fromisoformat(period["start"])
        end = date.fromisoformat(period["end"])
    except (KeyError, TypeError, ValueError) as error:
        raise GenerationError("reference_period must have ISO start and end dates.") from error
    if end < start:
        raise GenerationError("reference_period.end must not be before start.")

    if "dataset" in data:
        dataset = data["dataset"]
    else:
        weeks = data.get("model_inputs")
        if not isinstance(weeks, list) or not weeks or not isinstance(weeks[0], dict):
            raise GenerationError('Input JSON must contain a "dataset" or "model_inputs".')
        dataset = {key: value for key, value in weeks[0].items() if key != "week"}
    if not isinstance(dataset, dict):
        raise GenerationError('"dataset" must be an object.')

    week_rules = metadata.get("week_rules", dataset.get("week_rules", []))
    dataset["week_rules"] = week_rules
    required = ("groups", "study_plan", "workload", "rooms", "time_slots")
    missing = [key for key in required if not isinstance(dataset.get(key), list)]
    if missing:
        raise GenerationError("Dataset is missing arrays: " + ", ".join(missing) + ".")

    module_start_value = metadata.get("module_start", start.isoformat())
    try:
        module_start = date.fromisoformat(module_start_value)
    except (TypeError, ValueError) as error:
        raise GenerationError("metadata.module_start must be an ISO date.") from error
    return dataset, start, end, module_start


def _week_ranges(start: date, end: date, module_start: date):
    module_monday = module_start - timedelta(days=module_start.weekday())
    cursor = start
    while cursor <= end:
        week_end = min(cursor + timedelta(days=6), end)
        week_number = ((cursor - module_monday).days // 7) + 1
        yield cursor, week_end, week_number
        cursor = week_end + timedelta(days=1)


def _request_week(
    model: str,
    api_key: str,
    dataset: dict[str, Any],
    week_start: date,
    week_end: date,
    week_number: int,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    payload = {
        **dataset,
        "week": {
            "start": week_start.isoformat(),
            "end": week_end.isoformat(),
            "number": week_number,
        },
    }
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                "Create the complete timetable for exactly the supplied week. This is "
                "an independent request: do not defer any work to another call. "
                "Use week.number as the module week number and return only the required "
                "JSON object.\n"
                + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            ),
        },
    ]
    request_data = json.dumps(
        {"model": model, "temperature": 0, "messages": messages},
        ensure_ascii=False,
    ).encode("utf-8")
    request = urllib.request.Request(
        OPENROUTER_CHAT_URL,
        data=request_data,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "X-Title": "Schedule HSE monthly test",
        },
        method="POST",
    )
    started_at = time.monotonic()
    waiting = threading.Event()

    def report_waiting() -> None:
        while not waiting.wait(PROGRESS_INTERVAL_SECONDS):
            elapsed = int(time.monotonic() - started_at)
            print(f"  still waiting for {model} ({elapsed}s elapsed)", flush=True)

    progress_thread = threading.Thread(target=report_waiting, daemon=True)
    print(
        f"  sent; waiting for response (timeout {REQUEST_TIMEOUT_SECONDS}s)",
        flush=True,
    )
    progress_thread.start()
    try:
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            response_data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise GenerationError(f"OpenRouter returned HTTP {error.code}: {detail[:500]}") from error
    except urllib.error.URLError as error:
        raise GenerationError(f"Could not reach OpenRouter: {error.reason}") from error
    except TimeoutError as error:
        raise GenerationError("The OpenRouter request timed out.") from error
    except json.JSONDecodeError as error:
        raise GenerationError("OpenRouter returned an invalid JSON response.") from error
    finally:
        waiting.set()
        progress_thread.join(timeout=1)

    try:
        content = response_data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        raise GenerationError("OpenRouter response did not contain message content.") from error
    if not isinstance(content, str) or not content.strip():
        raise GenerationError("The model returned an empty response.")
    schedule = _extract_json(content)
    _validate_schedule(schedule, week_start, week_end, dataset, week_number)
    usage = response_data.get("usage") or {}
    actual_model = str(response_data.get("model") or model)
    return schedule, usage, actual_model


def _request_week_with_fallback(
    models: list[str],
    api_key: str,
    dataset: dict[str, Any],
    week_start: date,
    week_end: date,
    week_number: int,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    errors = []
    for model in models:
        print(f"  trying {model}", flush=True)
        try:
            return _request_week(
                model,
                api_key,
                dataset,
                week_start,
                week_end,
                week_number,
            )
        except GenerationError as error:
            errors.append(f"{model}: {error}")
            print(f"  failed: {error}", flush=True)
    detail = "\n".join(errors)
    raise GenerationError(
        f"All configured models failed for week {week_number}:\n{detail}"
    )


def run(
    input_path: Path,
    output_path: Path,
    model: str,
    *,
    dry_run: bool = False,
) -> None:
    dataset, start, end, module_start = _load_input(input_path)
    ranges = list(_week_ranges(start, end, module_start))
    models = [model, *(candidate for candidate in DEFAULT_MODELS if candidate != model)]
    print(f"Model fallback order: {', '.join(models)}", flush=True)
    print(
        f"Period: {start.isoformat()}..{end.isoformat()} ({len(ranges)} weekly requests)",
        flush=True,
    )
    print(f"Input: {input_path}", flush=True)
    if dry_run:
        for week_start, week_end, week_number in ranges:
            print(
                f"  week {week_number}: {week_start.isoformat()}..{week_end.isoformat()}",
                flush=True,
            )
        print("Dry run: no model request was sent.", flush=True)
        return

    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        raise GenerationError("OPENROUTER_API_KEY is missing from .env or environment.")

    all_entries = []
    all_unscheduled = []
    week_results = []
    for week_start, week_end, week_number in ranges:
        print(f"Requesting week {week_number}: {week_start}..{week_end}", flush=True)
        schedule, usage, actual_model = _request_week_with_fallback(
            models,
            api_key,
            dataset,
            week_start,
            week_end,
            week_number,
        )
        all_entries.extend(schedule["entries"])
        all_unscheduled.extend(
            {**item, "week": week_number} for item in schedule["unscheduled"]
        )
        week_results.append(
            {
                "week": week_number,
                "start": week_start.isoformat(),
                "end": week_end.isoformat(),
                "model": actual_model,
                "usage": usage,
            }
        )
        print(
            f"  received {len(schedule['entries'])} entries, "
            f"{len(schedule['unscheduled'])} unscheduled",
            flush=True,
        )

    result = {
        "models_tried_in_order": models,
        "period": {"start": start.isoformat(), "end": end.isoformat()},
        "weeks": week_results,
        "schedule": {"entries": all_entries, "unscheduled": all_unscheduled},
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Saved schedule: {output_path}", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate a monthly timetable using one OpenRouter model."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--model",
        default=DEFAULT_MODELS[0],
        help="Preferred OpenRouter model; remaining free models are tried on errors.",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    try:
        run(args.input, args.output, args.model, dry_run=args.dry_run)
    except GenerationError as error:
        print(f"Generation failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
