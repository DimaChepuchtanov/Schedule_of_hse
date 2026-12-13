from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .exceptions import GenerationError
from .parsing import extract_json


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
        "lesson_blocks": blocks,
    }
    system_prompt = """
You schedule a real university timetable for one week. Return JSON only.
Assign each supplied lesson block to exactly one allowed date and time period.
A block is one occupied group slot. Its components (including parallel subgroups)
must all happen simultaneously, so never split a block across dates or periods.
The block's groups, component teachers, and assigned rooms are fixed resources:
do not change, omit, merge, or invent them.
Never place the same group, teacher, or non-empty building/room in two different
blocks at the same date and period. Respect teacher_days_off (weekday numbers
use Monday=0 through Sunday=6). Schedule only allowed dates and listed time slots.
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
