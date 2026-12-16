from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

WEEKDAYS = {
    "monday": 0,
    "понедельник": 0,
    "tuesday": 1,
    "вторник": 1,
    "wednesday": 2,
    "среда": 2,
    "thursday": 3,
    "четверг": 3,
    "friday": 4,
    "пятница": 4,
    "saturday": 5,
    "суббота": 5,
    "sunday": 6,
    "воскресенье": 6,
}
ONLY_PREFIX = re.compile(r"^только\s+(.+)$")
COMPUTER_MARKERS = ("компьют", "computer")
DEFAULT_COMPUTER_ROOMS = (
    {"building": "Корпус 1", "number": "202", "room_type": "Компьютерный класс"},
    {"building": "Корпус 1", "number": "301", "room_type": "Компьютерный класс"},
    {"building": "Корпус 2", "number": "210", "room_type": "Компьютерный класс"},
)


@dataclass(frozen=True)
class ParsedRestriction:
    text: str
    days_off: frozenset[int]
    days_only: frozenset[int]
    computer_room: bool


@dataclass(frozen=True)
class AppliedConstraint:
    id: str
    text: str
    parsed: ParsedRestriction
    teacher_code: str
    block_ids: tuple[str, ...]


def parse_restriction(text: str) -> ParsedRestriction:
    raw = str(text or "").replace("\xa0", " ").strip()
    if not raw:
        return ParsedRestriction(
            text="", days_off=frozenset(), days_only=frozenset(), computer_room=False
        )
    computer_room = any(marker in raw.casefold() for marker in COMPUTER_MARKERS)
    weekday_part = raw
    for marker in COMPUTER_MARKERS:
        weekday_part = re.sub(re.escape(marker) + r"[а-яa-z ]*", "", weekday_part, flags=re.I)
    weekday_part = re.sub(r"[;,.]+", " ", weekday_part)
    weekday_part = re.sub(r"\s+", " ", weekday_part).strip().casefold()
    days_off: set[int] = set()
    days_only: set[int] = set()
    if weekday_part:
        only_match = ONLY_PREFIX.match(weekday_part)
        if only_match:
            weekday = WEEKDAYS.get(only_match.group(1).strip())
            if weekday is not None:
                days_only.add(weekday)
        else:
            weekday = WEEKDAYS.get(weekday_part)
            if weekday is not None:
                days_off.add(weekday)
    return ParsedRestriction(
        text=raw,
        days_off=frozenset(days_off),
        days_only=frozenset(days_only),
        computer_room=computer_room,
    )


def computer_rooms(dataset: dict[str, Any]) -> list[dict[str, str]]:
    rooms = dataset.get("computer_rooms") or list(DEFAULT_COMPUTER_ROOMS)
    result = []
    for room in rooms:
        building = str(room.get("building") or "").strip()
        number = str(room.get("number") or "").strip()
        if building and number:
            result.append(
                {
                    "building": building,
                    "number": number,
                    "room_type": str(room.get("room_type") or "Компьютерный класс"),
                }
            )
    return result


def is_computer_room(building: str, number: str, dataset: dict[str, Any]) -> bool:
    key = (building.strip(), number.strip())
    return any((room["building"], room["number"]) == key for room in computer_rooms(dataset))


def load_constraints(dataset: dict[str, Any]) -> list[AppliedConstraint]:
    raw_items = dataset.get("constraints")
    if not isinstance(raw_items, list):
        return []
    blocks = {str(block["id"]): block for block in dataset.get("lesson_blocks") or []}
    result: list[AppliedConstraint] = []
    for index, item in enumerate(raw_items, 1):
        if not isinstance(item, dict):
            continue
        parsed = parse_restriction(str(item.get("text") or ""))
        if not parsed.text or (
            not parsed.days_off and not parsed.days_only and not parsed.computer_room
        ):
            continue
        teacher_code = str(item.get("teacher_code") or "").strip()
        listed = tuple(str(block_id) for block_id in item.get("block_ids") or [] if str(block_id))
        if listed:
            block_ids = listed
        elif teacher_code:
            block_ids = tuple(
                block_id
                for block_id, block in blocks.items()
                if _block_has_teacher(block, teacher_code)
            )
        else:
            continue
        result.append(
            AppliedConstraint(
                id=str(item.get("id") or f"c{index}"),
                text=parsed.text,
                parsed=parsed,
                teacher_code=teacher_code,
                block_ids=block_ids,
            )
        )
    return result


def constraint_violations(
    dataset: dict[str, Any],
    placed: dict[str, tuple[date, int]],
    room_overrides: dict[str, tuple[str, str]] | None = None,
) -> list[str]:
    overrides = room_overrides or {}
    blocks = {str(block["id"]): block for block in dataset.get("lesson_blocks") or []}
    issues: list[str] = []
    for constraint in load_constraints(dataset):
        for block_id in constraint.block_ids:
            if block_id not in placed:
                issues.append(f"Constraint {constraint.id!r}: block {block_id} is not scheduled.")
                continue
            day, _period = placed[block_id]
            block = blocks[block_id]
            if day.weekday() in constraint.parsed.days_off:
                issues.append(
                    f"Constraint {constraint.id!r}: block {block_id} uses a forbidden weekday."
                )
            if constraint.parsed.days_only and day.weekday() not in constraint.parsed.days_only:
                issues.append(
                    f"Constraint {constraint.id!r}: block {block_id} must be on the allowed weekday only."
                )
            if constraint.parsed.computer_room:
                rooms = _block_rooms(block, overrides.get(block_id))
                if not rooms or any(
                    not is_computer_room(building, number, dataset) for building, number in rooms
                ):
                    issues.append(
                        f"Constraint {constraint.id!r}: block {block_id} must use a computer room."
                    )
    return issues


def _block_has_teacher(block: dict[str, Any], teacher_code: str) -> bool:
    return any(
        str(teacher.get("code") or "") == teacher_code
        for component in block.get("components") or []
        for teacher in component.get("teachers") or []
    )


def _block_rooms(block: dict[str, Any], override: tuple[str, str] | None) -> list[tuple[str, str]]:
    if override:
        return [override]
    rooms = []
    for component in block.get("components") or []:
        room = component.get("room") or {}
        building = str(room.get("building") or "").strip()
        number = str(room.get("number") or "").strip()
        if building and number:
            rooms.append((building, number))
    return rooms
