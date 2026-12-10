import re
from collections import defaultdict
from uuid import NAMESPACE_URL, uuid5

from .editor_xlsx import EDITOR_FORMAT, minutes
from .xlsx_reader import read_schedule_xlsx

ROOM_RE = re.compile(
    r"\((?P<room>[^()\[\],\n]+?)\s*\[(?P<building>\d+)\]"
    r"(?:\s*,\s*(?P<subgroup>\d+))?\s*\)",
)
TEACHER_RE = re.compile(
    r"\b[А-ЯЁ][а-яё]+(?:-[А-ЯЁа-яё]+)*\s+[А-ЯЁ]\s*\.\s*[А-ЯЁ]\s*\.",
)


def _legacy_parts(raw: str) -> list[str]:
    parts = []
    lines = []
    for line in raw.splitlines():
        if ROOM_RE.search(line):
            if parts and not any(item.strip() for item in lines):
                parts[-1].append(line)
            else:
                parts.append([*lines, line])
            lines = []
        else:
            lines.append(line)
    if not parts:
        return [raw]
    parts[-1].extend(lines)
    return ["\n".join(part).strip() for part in parts]


def _legacy_lesson(entry: dict, raw: str, lesson_id: str) -> dict:
    locations = {
        (match["room"].strip(), match["building"], match["subgroup"] or "")
        for match in ROOM_RE.finditer(raw)
    }
    room, building, subgroup = locations.pop() if len(locations) == 1 else ("", "", "")
    teachers = list(
        dict.fromkeys(" ".join(match.group().split()) for match in TEACHER_RE.finditer(raw))
    )
    return {
        **entry,
        "id": lesson_id,
        "raw": raw,
        "teachers": teachers,
        "teacher": ", ".join(teachers),
        "room": room,
        "building": building,
        "subgroup": subgroup,
    }


def read_editable_schedule(version) -> dict:
    data = read_schedule_xlsx(version.xlsx_file)
    if data.get("editor_format") == EDITOR_FORMAT:
        return data

    entries = []
    for entry in data["entries"]:
        for index, raw in enumerate(_legacy_parts(entry["raw"])):
            # Keep the same ID even before the first write in the editor format.
            identity = f"hse-schedule:{version.pk}:{entry['id']}:{index}"
            entries.append(_legacy_lesson(entry, raw, str(uuid5(NAMESPACE_URL, identity))))
    data["entries"] = entries
    return data


def _normalize(value: str) -> str:
    return re.sub(r"\s+", "", value.casefold().replace("ё", "е"))


def _shares_group(first: dict, second: dict) -> bool:
    groups = {_normalize(group) for group in first["groups"]}
    if not groups.intersection(_normalize(group) for group in second["groups"]):
        return False
    first_subgroup = first["subgroup"]
    second_subgroup = second["subgroup"]
    return not first_subgroup or not second_subgroup or first_subgroup == second_subgroup


def _physical_building(entry: dict) -> str:
    building = entry["building"]
    return building if building != "0" else ""


def _shared_resources(first: dict, second: dict) -> tuple[bool, bool, bool]:
    teachers = {_normalize(name) for name in first["teachers"]}
    shares_teacher = not teachers.isdisjoint(_normalize(name) for name in second["teachers"])
    building = _physical_building(first)
    shares_room = bool(
        building
        and building == _physical_building(second)
        and first["room"]
        and _normalize(first["room"]) == _normalize(second["room"])
    )
    return _shares_group(first, second), shares_teacher, shares_room


def _slot_intervals(data: dict) -> dict[int, tuple[int, int]]:
    return {
        slot["period"]: (minutes(slot["start"]), minutes(slot["end"])) for slot in data["times"]
    }


def _same_joint_lesson(first: dict, second: dict) -> bool:
    return (
        first["period"] == second["period"]
        and all(
            first[field] == second[field]
            for field in ("raw", "teachers", "room", "building", "subgroup")
        )
        and not _shares_group(first, second)
    )


def overlapping_lesson_ids(data: dict) -> list[str]:
    slots = _slot_intervals(data)
    by_day = defaultdict(list)
    for lesson in data["entries"]:
        by_day[lesson["date"]].append(lesson)

    overlaps = set()
    for lessons in by_day.values():
        active = []
        for lesson in sorted(lessons, key=lambda entry: slots[entry["period"]][0]):
            start, end = slots[lesson["period"]]
            active = [(other_end, other) for other_end, other in active if other_end > start]
            for _, other in active:
                if not _same_joint_lesson(lesson, other) and any(_shared_resources(lesson, other)):
                    overlaps.update((lesson["id"], other["id"]))
            active.append((end, lesson))
    return sorted(overlaps)


def move_conflicts(
    data: dict, lesson: dict, day: str, period: int, transfer_minutes: int
) -> tuple[list[str], list[str]]:
    slots = _slot_intervals(data)
    start, end = slots[period]
    building = _physical_building(lesson)
    conflicts, overlaps = [], []
    for other in data["entries"]:
        if other["id"] == lesson["id"] or other["date"] != day:
            continue
        other_start, other_end = slots[other["period"]]
        other_building = _physical_building(other)
        shares_group, shares_teacher, shares_room = _shared_resources(lesson, other)
        title = other["raw"].splitlines()[0]
        if start < other_end and other_start < end:
            if shares_group or shares_teacher or shares_room:
                overlaps.append(other["id"])
            if shares_group:
                conflicts.append(f"Группа или подгруппа занята на занятии «{title}».")
            if shares_teacher:
                conflicts.append(f"Преподаватель занят на занятии «{title}».")
            if shares_room:
                conflicts.append(f"Аудитория занята на занятии «{title}».")
        elif (
            (shares_group or shares_teacher)
            and building
            and other_building
            and building != other_building
            and max(other_start - end, start - other_end) < transfer_minutes
        ):
            conflicts.append(
                f"Между корпусами для занятия «{title}» требуется {transfer_minutes} мин."
            )
    return list(dict.fromkeys(conflicts)), overlaps
