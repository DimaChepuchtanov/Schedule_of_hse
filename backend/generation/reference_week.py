from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .constraints import (
    computer_rooms,
    constraint_violations,
    load_constraints,
)
from .exceptions import GenerationError
from .parsing import extract_json
from .prompts import AMENDMENT_SYSTEM_PROMPT


def load_reference_week(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        metadata = data["metadata"]
        dataset = data["dataset"]
        period = metadata["reference_period"]
        start = date.fromisoformat(period["start"])
        end = date.fromisoformat(period["end"])
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        raise GenerationError(f"Could not load a valid reference-week input: {error}") from error

    if not isinstance(metadata, dict) or not isinstance(dataset, dict):
        raise GenerationError('Reference-week input must contain "metadata" and "dataset" objects.')
    if end < start or (end - start).days > 6:
        raise GenerationError("Reference period must fit within one calendar week.")
    if (
        not dataset.get("groups")
        or not dataset.get("time_slots")
        or not dataset.get("lesson_blocks")
    ):
        raise GenerationError(
            "Reference-week input must include groups, time slots and lesson blocks."
        )
    if not isinstance(dataset["lesson_blocks"], list):
        raise GenerationError("Reference-week lesson_blocks must be a list.")
    source_periods = {int(slot["number"]) for slot in dataset["time_slots"]}
    for block in dataset["lesson_blocks"]:
        try:
            source_date = date.fromisoformat(block["source_date"])
            source_period = int(block["source_period"])
        except (KeyError, TypeError, ValueError) as error:
            raise GenerationError(
                f"Lesson block has invalid source date or period: {error}"
            ) from error
        if source_date < start or source_date > end or source_date.weekday() == 6:
            raise GenerationError(f"Lesson block {block.get('id')} is outside the reference week.")
        if source_period not in source_periods:
            raise GenerationError(f"Lesson block {block.get('id')} has an unknown source period.")

    return metadata, dataset


def build_reference_week_messages(
    metadata: dict[str, Any], dataset: dict[str, Any]
) -> list[dict[str, str]]:
    start = date.fromisoformat(metadata["reference_period"]["start"])
    end = date.fromisoformat(metadata["reference_period"]["end"])
    allowed_dates = [
        (start + timedelta(days=offset)).isoformat()
        for offset in range((end - start).days + 1)
        if (start + timedelta(days=offset)).weekday() < 6
    ]
    blocks = [
        {
            "id": block["id"],
            "groups": block["groups"],
            "components": [
                {
                    "id": component["id"],
                    "subject": component["subject"],
                    "lesson_type": component["lesson_type"],
                    "teachers": component["teachers"],
                    "room": component.get("room"),
                    "subgroup": component.get("subgroup", ""),
                }
                for component in block["components"]
            ],
        }
        for block in dataset["lesson_blocks"]
    ]
    request_data = {
        "allowed_dates": allowed_dates,
        "time_slots": dataset["time_slots"],
        "groups": dataset["groups"],
        "teacher_days_off": dataset.get("teacher_days_off") or {},
        "constraints": _prompt_constraints(dataset),
        "lesson_blocks": blocks,
    }
    system_prompt = """
You schedule a real university timetable for one week. Return JSON only.
Assign each supplied lesson block to exactly one allowed date and time period.
A block is one occupied group slot. Its components (including parallel subgroups)
must all happen simultaneously, so never split a block across dates or periods.
The block's groups, component teachers, and assigned rooms are fixed resources:
do not change, omit, merge, or invent them unless a constraint requires a computer room.
Never place the same group, teacher, or non-empty building/room in two different
blocks at the same date and period. Respect teacher_days_off (weekday numbers
use Monday=0 through Sunday=6).
Ограничения text:
- a weekday name such as «Понедельник» is a day the teacher must NOT teach;
- «Только понедельник» means that teacher may teach only on Monday;
- «Компьютерный класс» means every room of the listed blocks must be a computer room.
Schedule only allowed dates and listed time slots.
Schedule every block. If impossible, put its id and a brief reason in unscheduled.
Return exactly this shape:
{"assignments":[{"block_id":"...","date":"YYYY-MM-DD","period":1}],
 "unscheduled":[{"block_id":"...","reason":"..."}]}
Every input block id must occur exactly once across assignments and unscheduled.
""".strip()
    user_prompt = (
        "Create the complete weekly schedule from this data. Source dates and original "
        "periods are intentionally omitted; determine new placements.\n"
        + json.dumps(request_data, ensure_ascii=False, separators=(",", ":"))
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def validate_reference_week_response(
    dataset: dict[str, Any],
    metadata: dict[str, Any],
    response: dict[str, Any],
    *,
    room_overrides: dict[str, tuple[str, str]] | None = None,
    check_notes: bool = True,
) -> dict[str, Any]:
    assignments = response.get("assignments")
    unscheduled = response.get("unscheduled")
    if not isinstance(assignments, list) or not isinstance(unscheduled, list):
        raise GenerationError('Model JSON must contain "assignments" and "unscheduled" lists.')

    start = date.fromisoformat(metadata["reference_period"]["start"])
    end = date.fromisoformat(metadata["reference_period"]["end"])
    allowed_dates = {
        start + timedelta(days=offset)
        for offset in range((end - start).days + 1)
        if (start + timedelta(days=offset)).weekday() < 6
    }
    allowed_periods = {int(slot["number"]) for slot in dataset["time_slots"]}
    blocks = {str(block["id"]): block for block in dataset["lesson_blocks"]}
    issues: list[str] = []
    placed: dict[str, tuple[date, int]] = {}
    seen: set[str] = set()

    for index, item in enumerate(assignments, 1):
        if not isinstance(item, dict):
            issues.append(f"assignments[{index}] is not an object.")
            continue
        block_id = str(item.get("block_id", ""))
        if block_id not in blocks:
            issues.append(f"assignments[{index}] references unknown block {block_id!r}.")
            continue
        if block_id in seen:
            issues.append(f"Block {block_id} occurs more than once.")
            continue
        seen.add(block_id)
        try:
            day = date.fromisoformat(str(item["date"]))
            period = int(item["period"])
        except (KeyError, TypeError, ValueError):
            issues.append(f"Block {block_id} has an invalid date or period.")
            continue
        if day not in allowed_dates:
            issues.append(f"Block {block_id} is outside allowed teaching dates.")
            continue
        if period not in allowed_periods:
            issues.append(f"Block {block_id} uses unknown period {period}.")
            continue
        placed[block_id] = (day, period)

    for index, item in enumerate(unscheduled, 1):
        if not isinstance(item, dict):
            issues.append(f"unscheduled[{index}] is not an object.")
            continue
        block_id = str(item.get("block_id", ""))
        if block_id not in blocks:
            issues.append(f"unscheduled[{index}] references unknown block {block_id!r}.")
            continue
        if block_id in seen:
            issues.append(f"Block {block_id} occurs more than once.")
            continue
        seen.add(block_id)

    missing = set(blocks) - seen
    if missing:
        issues.append(f"Model omitted {len(missing)} blocks.")

    days_off = dataset.get("teacher_days_off") or {}
    resource_slots: dict[tuple[str, Any], list[str]] = defaultdict(list)
    for block_id, (day, period) in placed.items():
        block = blocks[block_id]
        slot = (day.isoformat(), period)
        teachers = {
            str(teacher["code"])
            for component in block["components"]
            for teacher in component.get("teachers") or []
        }
        if room_overrides and block_id in room_overrides:
            rooms = {room_overrides[block_id]}
        else:
            rooms = {
                (str(room.get("building") or ""), str(room.get("number") or ""))
                for component in block["components"]
                if (room := component.get("room"))
            }
        resources = [("group", str(group)) for group in block["groups"]]
        resources.extend(("teacher", teacher) for teacher in teachers)
        resources.extend(
            ("room", f"{building}/{number}") for building, number in rooms if building and number
        )
        for kind, resource in resources:
            resource_slots[kind, (resource, slot)].append(block_id)
        for teacher in teachers:
            if day.weekday() in {int(value) for value in days_off.get(teacher, [])}:
                issues.append(f"Block {block_id} uses unavailable teacher {teacher} on {day}.")

    for (kind, (resource, slot)), block_ids in resource_slots.items():
        if len(block_ids) > 1:
            issues.append(
                f"{kind.capitalize()} {resource} conflicts at {slot[0]} period {slot[1]} "
                f"in blocks {', '.join(block_ids)}."
            )
    if check_notes:
        issues.extend(constraint_violations(dataset, placed, room_overrides))

    requested_components = sum(len(block["components"]) for block in blocks.values())
    scheduled_components = sum(len(blocks[block_id]["components"]) for block_id in placed)
    requested_group_periods = sum(len(block["groups"]) for block in blocks.values())
    scheduled_group_periods = sum(len(blocks[block_id]["groups"]) for block_id in placed)
    return {
        "valid": not issues and not missing and not unscheduled,
        "issues": issues,
        "summary": {
            "blocks_requested": len(blocks),
            "blocks_scheduled": len(placed),
            "blocks_unscheduled": len(unscheduled),
            "blocks_missing": len(missing),
            "components_requested": requested_components,
            "components_scheduled": scheduled_components,
            "group_periods_requested": requested_group_periods,
            "group_periods_scheduled": scheduled_group_periods,
        },
    }


def parse_reference_week_response(text: str) -> dict[str, Any]:
    return extract_json(text)


def assignments_from_solver_result(result: dict[str, Any]) -> list[dict[str, Any]]:
    assignments: dict[str, dict[str, Any]] = {}
    try:
        entries = result["schedule"]["entries"]
    except (KeyError, TypeError) as error:
        raise GenerationError("Solver result must contain schedule.entries.") from error
    for entry in entries:
        block_id = str(entry.get("source_block") or "")
        if not block_id:
            continue
        assignments[block_id] = {
            "block_id": block_id,
            "date": entry["date"],
            "period": int(entry["period"]),
            "building": str(entry.get("building") or ""),
            "room": str(entry.get("room") or ""),
        }
    return list(assignments.values())


def apply_assignment_changes(
    assignments: list[dict[str, Any]],
    changes: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, tuple[str, str]]]:
    by_id = {str(item["block_id"]): dict(item) for item in assignments}
    room_overrides: dict[str, tuple[str, str]] = {}
    for index, change in enumerate(changes, 1):
        if not isinstance(change, dict):
            raise GenerationError(f"changes[{index}] is not an object.")
        block_id = str(change.get("block_id") or "")
        if block_id not in by_id:
            raise GenerationError(f"changes[{index}] references unknown block {block_id!r}.")
        current = by_id[block_id]
        if "date" in change:
            current["date"] = str(change["date"])
        if "period" in change:
            current["period"] = int(change["period"])
        building = str(change.get("building") or current.get("building") or "").strip()
        room = str(change.get("room") or current.get("room") or "").strip()
        if change.get("building") or change.get("room"):
            current["building"] = building
            current["room"] = room
            room_overrides[block_id] = (building, room)
        by_id[block_id] = current
    return list(by_id.values()), room_overrides


def apply_safe_amendments(
    metadata: dict[str, Any],
    dataset: dict[str, Any],
    assignments: list[dict[str, Any]],
    changes: list[dict[str, Any]],
) -> dict[str, Any]:
    blocks = {str(block["id"]): block for block in dataset["lesson_blocks"]}
    occupancy, by_id = _build_occupancy(assignments, blocks)
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    planned: dict[str, tuple[dict[str, Any], date, int, list[tuple[str, str]]]] = {}
    originals: dict[str, tuple[date, int, list[tuple[str, str]]]] = {}
    for change in changes:
        if not isinstance(change, dict):
            rejected.append({"reason": "not an object"})
            continue
        block_id = str(change.get("block_id") or "")
        if block_id not in by_id:
            rejected.append({**change, "reason": f"unknown block {block_id}"})
            continue
        current = by_id[block_id]
        day = date.fromisoformat(str(change.get("date") or current["date"]))
        period = int(change.get("period") or current["period"])
        rooms = _change_rooms(change, current, blocks[block_id])
        planned[block_id] = (change, day, period, rooms)
        originals[block_id] = (
            date.fromisoformat(str(current["date"])),
            int(current["period"]),
            _item_rooms(current, blocks[block_id]),
        )
    for block_id in planned:
        _release(occupancy, by_id, blocks, block_id)
    for block_id, (change, day, period, rooms) in planned.items():
        if _try_place(occupancy, by_id, blocks, block_id, day, period, rooms):
            accepted.append(change)
            continue
        snapped = _snap_to_free_slot(
            metadata, dataset, occupancy, by_id, blocks, block_id, rooms, preferred_day=day
        )
        if snapped:
            accepted.append({**change, **snapped, "snapped": True})
            continue
        orig_day, orig_period, orig_rooms = originals[block_id]
        if _try_place(occupancy, by_id, blocks, block_id, orig_day, orig_period, orig_rooms):
            rejected.append({**change, "reason": "target slot is already occupied"})
            continue
        fallback = _snap_to_free_slot(
            metadata, dataset, occupancy, by_id, blocks, block_id, orig_rooms
        )
        if fallback:
            accepted.append({**change, **fallback, "snapped": True})
        else:
            rejected.append({**change, "reason": "no free slot left"})
    room_overrides = {
        block_id: (str(item.get("building") or ""), str(item.get("room") or ""))
        for block_id, item in by_id.items()
        if item.get("building") and item.get("room")
    }
    return {
        "assignments": list(by_id.values()),
        "room_overrides": room_overrides,
        "accepted_changes": accepted,
        "rejected_changes": rejected,
    }


def placed_from_assignments(
    assignments: list[dict[str, Any]],
) -> dict[str, tuple[date, int]]:
    placed: dict[str, tuple[date, int]] = {}
    for item in assignments:
        placed[str(item["block_id"])] = (date.fromisoformat(str(item["date"])), int(item["period"]))
    return placed


def build_amendment_messages(
    metadata: dict[str, Any],
    dataset: dict[str, Any],
    assignments: list[dict[str, Any]],
) -> list[dict[str, str]]:
    request_data = build_amendment_request(metadata, dataset, assignments)
    user_prompt = (
        "Вот вся неделя и сырые notes. Править минимум: нарушения notes, "
        "перегруз дня (больше 5 пар у группы) и тех, кого надо сдвинуть с клетки. "
        "Растяни нагрузку на понедельник–пятницу: не складывай неделю в 2–3 дня "
        "и не оставляй пустые будни, если в другие дни уже 5+ пар. "
        "Суббота только утром (пары 1–3) и только если будни уже не вмещают. "
        "Не переноси всех на понедельник и не ставь 7–8 пар в один день. "
        "У группы в один день пары только подряд, без окон (не 1-я и 3-я). "
        "Если слот свободен — бери из open. Если занят — перенеси жильца на "
        "недогруженный другой день или пару, затем поставь блок из notes. "
        "Ответ — JSON с ключами changes и unscheduled.\n"
        + json.dumps(request_data, ensure_ascii=False, separators=(",", ":"))
    )
    return [
        {"role": "system", "content": AMENDMENT_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]


def build_amendment_request(
    metadata: dict[str, Any],
    dataset: dict[str, Any],
    assignments: list[dict[str, Any]],
) -> dict[str, Any]:
    start = date.fromisoformat(metadata["reference_period"]["start"])
    end = date.fromisoformat(metadata["reference_period"]["end"])
    allowed_dates = [
        (start + timedelta(days=offset)).isoformat()
        for offset in range((end - start).days + 1)
        if (start + timedelta(days=offset)).weekday() < 6
    ]
    blocks = {str(block["id"]): block for block in dataset["lesson_blocks"]}
    occupancy, by_id = _build_occupancy(assignments, blocks)
    weekday_names = (
        "понедельник",
        "вторник",
        "среда",
        "четверг",
        "пятница",
        "суббота",
    )
    return {
        "allowed_dates": allowed_dates,
        "date_weekdays": {
            value: weekday_names[date.fromisoformat(value).weekday()] for value in allowed_dates
        },
        "time_slots": [{"number": int(slot["number"])} for slot in dataset["time_slots"]],
        "computer_rooms": computer_rooms(dataset),
        "notes": _constraint_notes(metadata, dataset, occupancy, by_id, blocks),
        "week_grid": _week_grid(assignments, blocks),
    }


def _prompt_constraints(dataset: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "id": item.id,
            "text": item.text,
            "teacher_code": item.teacher_code,
            "block_ids": list(item.block_ids),
            "days_off": sorted(item.parsed.days_off),
            "days_only": sorted(item.parsed.days_only),
            "computer_room": item.parsed.computer_room,
        }
        for item in load_constraints(dataset)
    ]


def _constraint_notes(
    metadata: dict[str, Any],
    dataset: dict[str, Any],
    occupancy: dict[tuple[str, str, str, int], str],
    by_id: dict[str, dict[str, Any]],
    blocks: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    notes = []
    for item in dataset.get("constraints") or []:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        teacher_code = str(item.get("teacher_code") or "").strip()
        listed = [str(block_id) for block_id in item.get("block_ids") or [] if str(block_id)]
        if listed:
            block_ids = listed
        elif teacher_code:
            block_ids = [
                block_id
                for block_id, block in blocks.items()
                if any(
                    str(teacher.get("code") or "") == teacher_code
                    for component in block.get("components") or []
                    for teacher in component.get("teachers") or []
                )
            ]
        else:
            block_ids = []
        note_blocks = []
        for block_id in block_ids:
            if block_id not in by_id or block_id not in blocks:
                continue
            current = by_id[block_id]
            note_blocks.append(
                {
                    "id": block_id,
                    "now": {
                        "date": current["date"],
                        "period": int(current["period"]),
                        "building": current.get("building") or "",
                        "room": current.get("room") or "",
                    },
                    "open": _open_slots(metadata, dataset, occupancy, by_id, blocks, block_id),
                }
            )
        notes.append(
            {
                "text": text,
                "teacher_code": teacher_code,
                "blocks": note_blocks,
            }
        )
    return notes


def _week_grid(
    assignments: list[dict[str, Any]], blocks: dict[str, dict[str, Any]]
) -> dict[str, dict[str, list[dict[str, Any]]]]:
    grid: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for item in assignments:
        block_id = str(item["block_id"])
        if block_id not in blocks:
            continue
        rooms = _item_rooms(item, blocks[block_id])
        teachers = sorted(
            {
                str(teacher["code"])
                for component in blocks[block_id]["components"]
                for teacher in component.get("teachers") or []
            }
        )
        grid[str(item["date"])][str(int(item["period"]))].append(
            {
                "id": block_id,
                "g": list(blocks[block_id]["groups"]),
                "t": teachers,
                "r": [f"{building}/{number}" for building, number in rooms],
            }
        )
    return {day: dict(periods) for day, periods in grid.items()}


def _build_occupancy(
    assignments: list[dict[str, Any]],
    blocks: dict[str, dict[str, Any]],
) -> tuple[dict[tuple[str, str, str, int], str], dict[str, dict[str, Any]]]:
    occupancy: dict[tuple[str, str, str, int], str] = {}
    by_id = {str(item["block_id"]): dict(item) for item in assignments}
    for block_id, item in by_id.items():
        if block_id not in blocks:
            continue
        day = date.fromisoformat(str(item["date"]))
        period = int(item["period"])
        for key in _resource_keys(
            blocks[block_id], _item_rooms(item, blocks[block_id]), day, period
        ):
            occupancy.setdefault(key, block_id)
    return occupancy, by_id


def _item_rooms(item: dict[str, Any], block: dict[str, Any]) -> list[tuple[str, str]]:
    building = str(item.get("building") or "").strip()
    room = str(item.get("room") or "").strip()
    if building and room:
        return [(building, room)]
    rooms = []
    for component in block.get("components") or []:
        spec = component.get("room") or {}
        building = str(spec.get("building") or "").strip()
        number = str(spec.get("number") or "").strip()
        if building and number:
            rooms.append((building, number))
    return rooms


def _change_rooms(
    change: dict[str, Any], current: dict[str, Any], block: dict[str, Any]
) -> list[tuple[str, str]]:
    building = str(change.get("building") or current.get("building") or "").strip()
    room = str(change.get("room") or current.get("room") or "").strip()
    if building and room:
        return [(building, room)]
    return _item_rooms(current, block)


def _resource_keys(
    block: dict[str, Any],
    rooms: list[tuple[str, str]],
    day: date,
    period: int,
) -> list[tuple[str, str, str, int]]:
    keys = [("group", str(group), day.isoformat(), period) for group in block["groups"]]
    teachers = {
        str(teacher["code"])
        for component in block["components"]
        for teacher in component.get("teachers") or []
    }
    keys.extend(("teacher", teacher, day.isoformat(), period) for teacher in teachers)
    keys.extend(
        ("room", f"{building}/{number}", day.isoformat(), period)
        for building, number in rooms
        if building and number
    )
    return keys


def _release(
    occupancy: dict[tuple[str, str, str, int], str],
    by_id: dict[str, dict[str, Any]],
    blocks: dict[str, dict[str, Any]],
    block_id: str,
) -> None:
    block = blocks[block_id]
    current = by_id[block_id]
    old_day = date.fromisoformat(str(current["date"]))
    old_period = int(current["period"])
    old_rooms = _item_rooms(current, block)
    for key in _resource_keys(block, old_rooms, old_day, old_period):
        if occupancy.get(key) == block_id:
            del occupancy[key]


def _try_place(
    occupancy: dict[tuple[str, str, str, int], str],
    by_id: dict[str, dict[str, Any]],
    blocks: dict[str, dict[str, Any]],
    block_id: str,
    day: date,
    period: int,
    rooms: list[tuple[str, str]],
) -> bool:
    block = blocks[block_id]
    current = by_id[block_id]
    _release(occupancy, by_id, blocks, block_id)
    clash = any(
        occupancy.get(key) not in {None, block_id}
        for key in _resource_keys(block, rooms, day, period)
    )
    if clash or _creates_group_window(by_id, blocks, block_id, day, period):
        return False
    for key in _resource_keys(block, rooms, day, period):
        occupancy[key] = block_id
    current["date"] = day.isoformat()
    current["period"] = period
    if rooms:
        current["building"] = rooms[0][0]
        current["room"] = rooms[0][1]
    by_id[block_id] = current
    return True


def _creates_group_window(
    by_id: dict[str, dict[str, Any]],
    blocks: dict[str, dict[str, Any]],
    block_id: str,
    day: date,
    period: int,
) -> bool:
    iso = day.isoformat()
    for group in blocks[block_id]["groups"]:
        periods = [period]
        for other_id, item in by_id.items():
            if other_id == block_id or group not in (blocks.get(other_id) or {}).get("groups", []):
                continue
            if str(item.get("date")) != iso:
                continue
            periods.append(int(item["period"]))
        ordered = sorted(set(periods))
        if ordered and ordered[-1] - ordered[0] + 1 > len(ordered):
            return True
    return False


def _slot_taken(
    occupancy: dict[tuple[str, str, str, int], str],
    blocks: dict[str, dict[str, Any]],
    block_id: str,
    day: date,
    period: int,
    rooms: list[tuple[str, str]],
) -> bool:
    return any(
        occupancy.get(key) not in {None, block_id}
        for key in _resource_keys(blocks[block_id], rooms, day, period)
    )


def _open_slots(
    metadata: dict[str, Any],
    dataset: dict[str, Any],
    occupancy: dict[tuple[str, str, str, int], str],
    by_id: dict[str, dict[str, Any]],
    blocks: dict[str, dict[str, Any]],
    block_id: str,
    *,
    limit: int = 8,
) -> list[dict[str, Any]]:
    start = date.fromisoformat(metadata["reference_period"]["start"])
    end = date.fromisoformat(metadata["reference_period"]["end"])
    dates = [
        start + timedelta(days=offset)
        for offset in range((end - start).days + 1)
        if (start + timedelta(days=offset)).weekday() < 6
    ]
    periods = [int(slot["number"]) for slot in dataset["time_slots"]]
    current = by_id[block_id]
    room_options: list[tuple[str, str]] = []
    for building, number in [
        *_item_rooms(current, blocks[block_id]),
        *[(room["building"], room["number"]) for room in computer_rooms(dataset)],
    ]:
        if (building, number) not in room_options and building and number:
            room_options.append((building, number))
    if not room_options:
        room_options = [("", "")]
    moves: list[dict[str, Any]] = []
    for day in dates:
        for period in periods:
            for option in room_options:
                rooms = [option] if option != ("", "") else []
                if _slot_taken(occupancy, blocks, block_id, day, period, rooms):
                    continue
                moves.append(
                    {
                        "date": day.isoformat(),
                        "period": period,
                        "building": option[0],
                        "room": option[1],
                    }
                )
                if len(moves) >= limit:
                    return moves
    return moves


def _allowed_dates(metadata: dict[str, Any]) -> list[date]:
    start = date.fromisoformat(metadata["reference_period"]["start"])
    end = date.fromisoformat(metadata["reference_period"]["end"])
    return [
        start + timedelta(days=offset)
        for offset in range((end - start).days + 1)
        if (start + timedelta(days=offset)).weekday() < 6
    ]


def _snap_to_free_slot(
    metadata: dict[str, Any],
    dataset: dict[str, Any],
    occupancy: dict[tuple[str, str, str, int], str],
    by_id: dict[str, dict[str, Any]],
    blocks: dict[str, dict[str, Any]],
    block_id: str,
    preferred_rooms: list[tuple[str, str]],
    *,
    preferred_day: date | None = None,
) -> dict[str, Any] | None:
    periods = [int(slot["number"]) for slot in dataset["time_slots"]]
    room_options: list[tuple[str, str]] = []
    for building, number in [
        *preferred_rooms,
        *[(room["building"], room["number"]) for room in computer_rooms(dataset)],
        *_item_rooms(by_id[block_id], blocks[block_id]),
    ]:
        if (building, number) not in room_options and building and number:
            room_options.append((building, number))
    if not room_options:
        room_options = [("", "")]
    search_days = [preferred_day] if preferred_day is not None else _allowed_dates(metadata)
    for day in search_days:
        for period in periods:
            for option in room_options:
                rooms = [option] if option != ("", "") else []
                if _try_place(occupancy, by_id, blocks, block_id, day, period, rooms):
                    return {
                        "date": day.isoformat(),
                        "period": period,
                        "building": option[0],
                        "room": option[1],
                    }
    return None
