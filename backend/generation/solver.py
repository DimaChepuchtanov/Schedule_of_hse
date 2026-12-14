from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from ortools.sat.python import cp_model

from .exceptions import GenerationError

HOURS_PER_PERIOD = 2
MAX_GROUP_PERIODS_PER_DAY = 6
SATURDAY_MAX_PERIOD = 3
WEEKDAY_DAY_BONUS = 8000
SATURDAY_DAY_BONUS = 400
SATURDAY_PLACEMENT_PENALTY = 50_000
WEEKDAYS = {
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


@dataclass(frozen=True)
class LessonDemand:
    subject: str
    lesson_type: str
    groups: tuple[str, ...]
    requirement: str
    teacher_codes: tuple[str, ...]
    room_keys: tuple[tuple[str, str], ...]
    teacher_days_off: tuple[tuple[str, tuple[int, ...]], ...]
    unavailable_reason: str = ""


def solve_schedule(
    payload: dict[str, Any],
    *,
    max_time_seconds: int = 60,
    workers: int = 8,
) -> dict[str, Any]:
    if "lesson_blocks" in payload:
        return _solve_lesson_blocks(
            payload,
            max_time_seconds=max_time_seconds,
            workers=workers,
        )

    week_start, week_end, slots = _validate_payload(payload)
    groups = {str(row["Код группы"]): row for row in payload["groups"]}
    rooms = {
        (str(row["building"]), str(row["number"])): row
        for row in payload["rooms"]
        if row.get("is_active", True)
    }
    teachers = {
        str(row["Код преподавателя"]): str(row.get("Преподаватель") or "")
        for row in payload["workload"]
        if row.get("Код преподавателя")
    }
    demands = _build_demands(payload, groups, rooms, teachers)
    dates = [
        week_start + timedelta(days=offset)
        for offset in range((week_end - week_start).days + 1)
        if (week_start + timedelta(days=offset)).weekday() < 6
    ]
    date_slots = [
        (day, slot_number, slot_index)
        for day in dates
        for slot_index, slot_number in enumerate(slots)
    ]

    model = cp_model.CpModel()
    placements: dict[tuple[int, int], Any] = {}
    teacher_assignments: dict[tuple[int, int, str], Any] = {}
    room_assignments: dict[tuple[int, int, tuple[str, str]], Any] = {}
    group_slot_placements: dict[tuple[str, int], list[Any]] = defaultdict(list)
    teacher_slot_assignments: dict[tuple[str, int], list[Any]] = defaultdict(list)
    room_slot_assignments: dict[tuple[tuple[str, str], int], list[Any]] = defaultdict(list)
    teacher_budgets = _teacher_budgets(payload["workload"])

    for demand_index, demand in enumerate(demands):
        for slot_index, (day, period, _day_slot_index) in enumerate(date_slots):
            if not _slot_allowed(day, period):
                continue
            teacher_days_off = dict(demand.teacher_days_off)
            eligible_teachers = [
                code
                for code in demand.teacher_codes
                if day.weekday() not in teacher_days_off.get(code, ())
            ]
            if not eligible_teachers or demand.unavailable_reason:
                continue
            placed = model.NewBoolVar(f"placed_{demand_index}_{slot_index}")
            placements[demand_index, slot_index] = placed
            for group_code in demand.groups:
                group_slot_placements[group_code, slot_index].append(placed)

            choices = []
            for teacher_code in eligible_teachers:
                choice = model.NewBoolVar(f"teacher_{demand_index}_{slot_index}_{teacher_code}")
                teacher_assignments[demand_index, slot_index, teacher_code] = choice
                teacher_slot_assignments[teacher_code, slot_index].append(choice)
                choices.append(choice)
            model.Add(sum(choices) == placed)

            if demand.requirement != "online":
                room_choices = []
                for room_key in demand.room_keys:
                    choice = model.NewBoolVar(
                        f"room_{demand_index}_{slot_index}_{room_key[0]}_{room_key[1]}"
                    )
                    room_assignments[demand_index, slot_index, room_key] = choice
                    room_slot_assignments[room_key, slot_index].append(choice)
                    room_choices.append(choice)
                model.Add(sum(room_choices) == placed)

    for demand_index in range(len(demands)):
        possible = [
            placed for (index, _slot), placed in placements.items() if index == demand_index
        ]
        model.Add(sum(possible) <= 1)

    for placements_for_slot in group_slot_placements.values():
        model.Add(sum(placements_for_slot) <= 1)
    for assignments_for_slot in teacher_slot_assignments.values():
        model.Add(sum(assignments_for_slot) <= 1)
    for assignments_for_slot in room_slot_assignments.values():
        model.Add(sum(assignments_for_slot) <= 1)

    for (teacher_code, subject, direction, course, lesson_kind), budget in teacher_budgets.items():
        matching = []
        for (demand_index, _slot_index, candidate), choice in teacher_assignments.items():
            demand = demands[demand_index]
            group = groups[demand.groups[0]]
            if (
                candidate == teacher_code
                and demand.subject == subject
                and str(group.get("Направление")) == direction
                and str(group.get("Курс")) == course
                and _lesson_kind(demand.lesson_type) == lesson_kind
            ):
                matching.append(choice)
        if matching:
            model.Add(HOURS_PER_PERIOD * sum(matching) <= budget)

    gaps, day_used = _add_group_gap_variables(
        model, group_slot_placements, groups, date_slots
    )
    objective_terms = []
    for (_demand_index, slot_index), placed in placements.items():
        day, period, day_slot_index = date_slots[slot_index]
        objective_terms.append(1_000_000 * placed)
        objective_terms.append(-(period - 1) * 100 * placed)
        objective_terms.append(-day_slot_index * 10 * placed)
        if day.weekday() == 5:
            objective_terms.append(-SATURDAY_PLACEMENT_PENALTY * placed)
    objective_terms.extend(-200 * gap for gap in gaps)
    objective_terms.extend(weight * used for used, weight in day_used)
    model.Maximize(sum(objective_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max_time_seconds
    solver.parameters.num_search_workers = workers
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise GenerationError(f"OR-Tools could not find a schedule: {solver.StatusName(status)}.")

    entries = []
    unscheduled = []
    for demand_index, demand in enumerate(demands):
        selected = next(
            (
                slot_index
                for (index, slot_index), placed in placements.items()
                if index == demand_index and solver.BooleanValue(placed)
            ),
            None,
        )
        if selected is None:
            unscheduled.append(
                {
                    "subject": demand.subject,
                    "lesson_type": demand.lesson_type,
                    "groups": list(demand.groups),
                    "hours_left": HOURS_PER_PERIOD,
                    "reason": demand.unavailable_reason
                    or "Not placed under the weekly teacher, room and group constraints.",
                }
            )
            continue

        teacher_code = next(
            code
            for (index, slot_index, code), choice in teacher_assignments.items()
            if index == demand_index and slot_index == selected and solver.BooleanValue(choice)
        )
        room_key = None
        if demand.requirement != "online":
            room_key = next(
                key
                for (index, slot_index, key), choice in room_assignments.items()
                if index == demand_index and slot_index == selected and solver.BooleanValue(choice)
            )
        day, period, _ = date_slots[selected]
        entries.append(
            {
                "date": day.isoformat(),
                "period": int(period),
                "groups": list(demand.groups),
                "subject": demand.subject,
                "lesson_type": demand.lesson_type,
                "teacher_code": teacher_code,
                "teacher": teachers[teacher_code],
                "building": room_key[0] if room_key else "",
                "room": room_key[1] if room_key else "",
            }
        )

    entries.sort(key=lambda entry: (entry["date"], entry["period"], entry["groups"]))
    group_periods_requested = sum(len(demand.groups) for demand in demands)
    group_periods_scheduled = sum(len(entry["groups"]) for entry in entries)
    return {
        "status": solver.StatusName(status),
        "objective": solver.ObjectiveValue(),
        "best_bound": solver.BestObjectiveBound(),
        "wall_time_seconds": round(solver.WallTime(), 3),
        "summary": {
            "lesson_periods_requested": len(demands),
            "lesson_periods_scheduled": len(entries),
            "lesson_periods_unscheduled": len(unscheduled),
            "group_periods_requested": group_periods_requested,
            "group_periods_scheduled": group_periods_scheduled,
        },
        "schedule": {"entries": entries, "unscheduled": unscheduled},
    }


def _solve_lesson_blocks(
    payload: dict[str, Any],
    *,
    max_time_seconds: int,
    workers: int,
) -> dict[str, Any]:
    try:
        week = payload["week"]
        week_start = date.fromisoformat(str(week["start"]))
        week_end = date.fromisoformat(str(week["end"]))
        periods = sorted({int(row["number"]) for row in payload["time_slots"]})
        groups = {str(row["Код группы"]): row for row in payload["groups"]}
        blocks = payload["lesson_blocks"]
    except (KeyError, TypeError, ValueError) as error:
        raise GenerationError(
            "Reference-week payload must contain dates, groups, time slots and lesson blocks."
        ) from error

    if week_end < week_start or (week_end - week_start).days > 6 or not periods:
        raise GenerationError("The requested period must fit within one week and have time slots.")
    if not groups or not isinstance(blocks, list) or not blocks:
        raise GenerationError("Reference-week payload must contain groups and lesson blocks.")

    teacher_days_off = {
        str(code): {int(day) for day in days}
        for code, days in (payload.get("teacher_days_off") or {}).items()
    }
    normalized_blocks = []
    teacher_names: dict[str, str] = {}
    for index, block in enumerate(blocks):
        block_id = str(block.get("id") or index + 1)
        block_groups = tuple(dict.fromkeys(str(code) for code in block.get("groups", [])))
        components = block.get("components")
        if not block_groups or any(code not in groups for code in block_groups):
            raise GenerationError(f"Lesson block {block_id!r} references unknown or empty groups.")
        if not isinstance(components, list) or not components:
            raise GenerationError(f"Lesson block {block_id!r} has no lesson components.")

        normalized_components = []
        block_teachers = set()
        block_rooms = set()
        for component in components:
            teachers = component.get("teachers") or []
            if not teachers:
                raise GenerationError(
                    f"Lesson block {block_id!r} has a component without a teacher."
                )
            normalized_teachers = []
            for teacher in teachers:
                code = str(teacher.get("code") or "").strip()
                name = str(teacher.get("name") or "").strip()
                if not code or not name:
                    raise GenerationError(f"Lesson block {block_id!r} has an invalid teacher.")
                if code in teacher_names and teacher_names[code] != name:
                    raise GenerationError(f"Teacher code {code!r} has conflicting names.")
                teacher_names[code] = name
                block_teachers.add(code)
                normalized_teachers.append({"code": code, "name": name})

            room = component.get("room")
            room_key = None
            if room:
                building = str(room.get("building") or "").strip()
                number = str(room.get("number") or "").strip()
                if not building or not number:
                    raise GenerationError(f"Lesson block {block_id!r} has an invalid room.")
                room_key = (building, number)
                block_rooms.add(room_key)
            normalized_components.append(
                {
                    "subject": str(component.get("subject") or "").strip(),
                    "lesson_type": str(component.get("lesson_type") or "").strip(),
                    "subgroup": str(component.get("subgroup") or "").strip(),
                    "raw": str(component.get("raw") or "").strip(),
                    "teachers": normalized_teachers,
                    "room": room,
                    "room_key": room_key,
                }
            )
        normalized_blocks.append(
            {
                "id": block_id,
                "groups": block_groups,
                "components": normalized_components,
                "teachers": tuple(sorted(block_teachers)),
                "rooms": tuple(sorted(block_rooms)),
            }
        )

    dates = [
        week_start + timedelta(days=offset)
        for offset in range((week_end - week_start).days + 1)
        if (week_start + timedelta(days=offset)).weekday() < 6
    ]
    date_slots = [
        (day, slot, slot_index) for day in dates for slot_index, slot in enumerate(periods)
    ]
    model = cp_model.CpModel()
    placements = {}
    group_slot_placements: dict[tuple[str, int], list[Any]] = defaultdict(list)
    teacher_slot_placements: dict[tuple[str, int], list[Any]] = defaultdict(list)
    room_slot_placements: dict[tuple[tuple[str, str], int], list[Any]] = defaultdict(list)

    for block_index, block in enumerate(normalized_blocks):
        unavailable_days = {
            day
            for teacher_code in block["teachers"]
            for day in teacher_days_off.get(teacher_code, ())
        }
        for slot_index, (day, period, _day_slot) in enumerate(date_slots):
            if not _slot_allowed(day, period) or day.weekday() in unavailable_days:
                continue
            placed = model.NewBoolVar(f"block_{block_index}_slot_{slot_index}")
            placements[block_index, slot_index] = placed
            for group_code in block["groups"]:
                group_slot_placements[group_code, slot_index].append(placed)
            for teacher_code in block["teachers"]:
                teacher_slot_placements[teacher_code, slot_index].append(placed)
            for room_key in block["rooms"]:
                room_slot_placements[room_key, slot_index].append(placed)
        possible = [placed for (index, _slot), placed in placements.items() if index == block_index]
        model.Add(sum(possible) <= 1)

    for assignments in (
        *group_slot_placements.values(),
        *teacher_slot_placements.values(),
        *room_slot_placements.values(),
    ):
        model.Add(sum(assignments) <= 1)

    gaps, day_used = _add_group_gap_variables(
        model, group_slot_placements, groups, date_slots
    )
    objective_terms = []
    for (_block_index, slot_index), placed in placements.items():
        day, period, day_slot = date_slots[slot_index]
        objective_terms.append(1_000_000 * placed)
        objective_terms.append(-(period - 1) * 100 * placed)
        objective_terms.append(-day_slot * 10 * placed)
        if day.weekday() == 5:
            objective_terms.append(-SATURDAY_PLACEMENT_PENALTY * placed)
    objective_terms.extend(-200 * gap for gap in gaps)
    objective_terms.extend(weight * used for used, weight in day_used)
    model.Maximize(sum(objective_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max_time_seconds
    solver.parameters.num_search_workers = workers
    status = solver.Solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise GenerationError(f"OR-Tools could not find a schedule: {solver.StatusName(status)}.")

    entries = []
    unscheduled = []
    scheduled_blocks = 0
    scheduled_group_periods = 0
    for block_index, block in enumerate(normalized_blocks):
        selected = next(
            (
                slot_index
                for (index, slot_index), placed in placements.items()
                if index == block_index and solver.BooleanValue(placed)
            ),
            None,
        )
        if selected is None:
            unscheduled.append(
                {
                    "block_id": block["id"],
                    "groups": list(block["groups"]),
                    "reason": "Not placed under the weekly group, teacher and room constraints.",
                }
            )
            continue

        scheduled_blocks += 1
        scheduled_group_periods += len(block["groups"])
        day, period, _ = date_slots[selected]
        for component in block["components"]:
            teachers = component["teachers"]
            room = component["room"] or {}
            entries.append(
                {
                    "date": day.isoformat(),
                    "period": int(period),
                    "groups": list(block["groups"]),
                    "subject": component["subject"],
                    "lesson_type": component["lesson_type"],
                    "teacher_code": teachers[0]["code"],
                    "teacher": ", ".join(teacher["name"] for teacher in teachers),
                    "teacher_codes": [teacher["code"] for teacher in teachers],
                    "teachers": [teacher["name"] for teacher in teachers],
                    "building": str(room.get("building") or ""),
                    "room": str(room.get("number") or ""),
                    "subgroup": component["subgroup"],
                    "source_block": block["id"],
                    "raw": component["raw"],
                }
            )

    entries.sort(
        key=lambda entry: (entry["date"], entry["period"], entry["groups"], entry["subject"])
    )
    requested_components = sum(len(block["components"]) for block in normalized_blocks)
    scheduled_components = len(entries)
    return {
        "status": solver.StatusName(status),
        "objective": solver.ObjectiveValue(),
        "best_bound": solver.BestObjectiveBound(),
        "wall_time_seconds": round(solver.WallTime(), 3),
        "summary": {
            "blocks_requested": len(normalized_blocks),
            "blocks_scheduled": scheduled_blocks,
            "blocks_unscheduled": len(unscheduled),
            "lesson_periods_requested": requested_components,
            "lesson_periods_scheduled": scheduled_components,
            "lesson_periods_unscheduled": requested_components - scheduled_components,
            "group_periods_requested": sum(len(block["groups"]) for block in normalized_blocks),
            "group_periods_scheduled": scheduled_group_periods,
        },
        "schedule": {"entries": entries, "unscheduled": unscheduled},
    }


def _validate_payload(payload: dict[str, Any]) -> tuple[date, date, list[int]]:
    try:
        week = payload["week"]
        start = date.fromisoformat(str(week["start"]))
        end = date.fromisoformat(str(week["end"]))
        periods = sorted({int(row["number"]) for row in payload["time_slots"]})
    except (KeyError, TypeError, ValueError) as error:
        raise GenerationError("Payload must contain valid week dates and time slots.") from error
    if end < start or (end - start).days > 6 or not periods:
        raise GenerationError("The requested period must fit within one week and have time slots.")
    if not payload.get("groups") or not payload.get("study_plan") or not payload.get("workload"):
        raise GenerationError("Groups, study plan and workload must not be empty.")
    return start, end, periods


def _build_demands(
    payload: dict[str, Any],
    groups: dict[str, dict[str, Any]],
    rooms: dict[tuple[str, str], dict[str, Any]],
    teachers: dict[str, str],
) -> list[LessonDemand]:
    budgets = _teacher_budgets(payload["workload"])
    teacher_rows = payload["workload"]
    rules = payload.get("week_rules") or []
    week_number = int(payload["week"].get("number") or 1)
    demands = []

    for row in payload["study_plan"]:
        hours = int(row.get("Часы") or 0)
        if hours < 0 or hours % HOURS_PER_PERIOD:
            raise GenerationError(
                f"Study-plan hours for {row.get('Предмет', '')!r} must be a non-negative "
                "multiple of two."
            )
        if not hours:
            continue

        audience = str(row.get("Для кого") or "").strip()
        if audience == "Каждая группа":
            target_sets = [
                (code,)
                for code, group in groups.items()
                if str(group.get("Направление")) == str(row.get("Направление"))
                and str(group.get("Курс")) == str(row.get("Курс"))
            ]
        else:
            target_groups = tuple(code.strip() for code in audience.split(",") if code.strip())
            if any(code not in groups for code in target_groups):
                raise GenerationError(
                    f"Study plan references unknown groups for {row.get('Предмет', '')!r}."
                )
            target_sets = [target_groups] if target_groups else []

        subject = str(row.get("Предмет") or "").strip()
        lesson_type = str(row.get("Вид занятия") or "").strip()
        lesson_kind = _lesson_kind(lesson_type)
        requirement = _room_requirement(str(row.get("Требования к аудитории") or ""))
        for targets in target_sets:
            active_groups = tuple(
                code
                for code in targets
                if not any(
                    str(rule.get("group")) == code
                    and str(rule.get("subject")) == subject
                    and week_number < int(rule.get("first_module_week", 1))
                    for rule in rules
                )
            )
            if not active_groups:
                continue
            first_group = groups[active_groups[0]]
            compatible_groups = all(
                str(groups[code].get("Направление")) == str(first_group.get("Направление"))
                and str(groups[code].get("Курс")) == str(first_group.get("Курс"))
                for code in active_groups
            )
            teacher_codes = tuple(
                sorted(
                    code
                    for code in teachers
                    if compatible_groups
                    and budgets.get(
                        (
                            code,
                            subject,
                            str(first_group.get("Направление")),
                            str(first_group.get("Курс")),
                            lesson_kind,
                        ),
                        0,
                    )
                    >= HOURS_PER_PERIOD
                )
            )
            headcount = sum(int(groups[code].get("Численность") or 0) for code in active_groups)
            room_keys = tuple(
                sorted(
                    key
                    for key, room in rooms.items()
                    if int(room.get("capacity") or 0) >= headcount
                    and _room_matches(requirement, str(room.get("room_type") or ""))
                )
            )
            days_off_by_teacher: dict[str, set[int]] = defaultdict(set)
            for teacher_row in teacher_rows:
                code = str(teacher_row.get("Код преподавателя") or "")
                if code not in teacher_codes:
                    continue
                if (
                    str(teacher_row.get("Предмет")) != subject
                    or str(teacher_row.get("Направление")) != str(first_group.get("Направление"))
                    or str(teacher_row.get("Курс")) != str(first_group.get("Курс"))
                ):
                    continue
                token = str(teacher_row.get("Ограничения") or "").strip().casefold()
                if token in WEEKDAYS:
                    days_off_by_teacher[code].add(WEEKDAYS[token])

            reason = ""
            if not teacher_codes:
                reason = "No teacher with a matching subject, course and lesson-type budget."
            elif requirement != "online" and not room_keys:
                reason = "No active room satisfies the capacity and room-type requirements."
            demands.extend(
                LessonDemand(
                    subject=subject,
                    lesson_type=lesson_type,
                    groups=active_groups,
                    requirement=requirement,
                    teacher_codes=teacher_codes,
                    room_keys=room_keys,
                    teacher_days_off=tuple(
                        (code, tuple(sorted(days)))
                        for code, days in sorted(days_off_by_teacher.items())
                    ),
                    unavailable_reason=reason,
                )
                for _ in range(hours // HOURS_PER_PERIOD)
            )
    return demands


def _slot_allowed(day: date, period: int) -> bool:
    weekday = day.weekday()
    if weekday >= 6:
        return False
    if weekday == 5:
        return int(period) <= SATURDAY_MAX_PERIOD
    return True


def _teacher_budgets(
    workload: list[dict[str, Any]],
) -> dict[tuple[str, str, str, str, str], int]:
    budgets: Counter[tuple[str, str, str, str, str]] = Counter()
    for row in workload:
        for lesson_kind, field in (
            ("lecture", "Лекции, часы"),
            ("seminar", "Семинары, часы"),
        ):
            key = (
                str(row.get("Код преподавателя") or ""),
                str(row.get("Предмет") or ""),
                str(row.get("Направление") or ""),
                str(row.get("Курс") or ""),
                lesson_kind,
            )
            budgets[key] += int(row.get(field) or 0)
    return dict(budgets)


def _lesson_kind(lesson_type: str) -> str:
    label = lesson_type.casefold()
    if "лекц" in label or "lecture" in label:
        return "lecture"
    if "семинар" in label or "seminar" in label:
        return "seminar"
    raise GenerationError(f"Unsupported lesson type: {lesson_type!r}.")


def _room_requirement(text: str) -> str:
    label = text.casefold()
    if "онлайн" in label or "online" in label:
        return "online"
    if "компьют" in label or "computer" in label:
        return "computer"
    if "лекцион" in label or "lecture" in label:
        return "lecture"
    return "any"


def _room_matches(requirement: str, room_type: str) -> bool:
    label = room_type.casefold()
    if requirement == "computer":
        return "компьют" in label or "computer" in label
    if requirement == "lecture":
        return "лекцион" in label or "lecture" in label
    return True


def _add_group_gap_variables(
    model: cp_model.CpModel,
    group_slot_placements: dict[tuple[str, int], list[Any]],
    groups: dict[str, dict[str, Any]],
    date_slots: list[tuple[date, int, int]],
) -> tuple[list[Any], list[tuple[Any, int]]]:
    dates = sorted({day for day, _period, _index in date_slots})
    period_numbers = sorted({period for _day, period, _index in date_slots})
    gaps: list[Any] = []
    day_used: list[tuple[Any, int]] = []
    for group_code in groups:
        for day in dates:
            day_slot_indexes = [
                slot_index
                for slot_index, (slot_day, _period, _day_index) in enumerate(date_slots)
                if slot_day == day
            ]
            occupied = []
            for slot_index in day_slot_indexes:
                assigned = group_slot_placements.get((group_code, slot_index), [])
                is_occupied = model.NewBoolVar(f"occupied_{group_code}_{slot_index}")
                model.Add(is_occupied == sum(assigned))
                occupied.append(is_occupied)
            for position in range(1, len(period_numbers) - 1):
                before = model.NewBoolVar(f"before_{group_code}_{day}_{position}")
                after = model.NewBoolVar(f"after_{group_code}_{day}_{position}")
                gap = model.NewBoolVar(f"gap_{group_code}_{day}_{position}")
                model.AddMaxEquality(before, occupied[:position])
                model.AddMaxEquality(after, occupied[position + 1 :])
                model.Add(gap <= before)
                model.Add(gap <= after)
                model.Add(gap + occupied[position] <= 1)
                model.Add(gap >= before + after - occupied[position] - 1)
                model.Add(gap == 0)
                gaps.append(gap)
            daily_limit = SATURDAY_MAX_PERIOD if day.weekday() == 5 else MAX_GROUP_PERIODS_PER_DAY
            model.Add(sum(occupied) <= daily_limit)
            used = model.NewBoolVar(f"day_used_{group_code}_{day.isoformat()}")
            model.AddMaxEquality(used, occupied)
            bonus = WEEKDAY_DAY_BONUS if day.weekday() < 5 else SATURDAY_DAY_BONUS
            day_used.append((used, bonus))
    return gaps, day_used
