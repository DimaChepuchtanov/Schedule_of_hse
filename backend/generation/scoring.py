from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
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
HOURS_PER_PERIOD = 2


@dataclass
class ScoreReport:
    parsed: bool
    hard: list[str] = field(default_factory=list)
    soft: list[str] = field(default_factory=list)
    placed: int = 0
    unscheduled: int = 0

    @property
    def feasible(self) -> bool:
        return self.parsed and not self.hard

    def as_dict(self) -> dict[str, Any]:
        return {
            "parsed": self.parsed,
            "feasible": self.feasible,
            "placed": self.placed,
            "unscheduled": self.unscheduled,
            "hard": self.hard,
            "soft": self.soft,
        }


def evaluate(payload: dict[str, Any], schedule: dict[str, Any]) -> ScoreReport:
    report = ScoreReport(
        parsed=True,
        placed=len(schedule["entries"]),
        unscheduled=len(schedule.get("unscheduled") or []),
    )
    groups = {item["Код группы"]: item for item in payload["groups"]}
    slots = {str(item["number"]) for item in payload["time_slots"]}
    rooms = {
        (item["building"], item["number"]): item
        for item in payload["rooms"]
        if item.get("is_active", True)
    }
    start = date.fromisoformat(payload["week"]["start"])
    end = date.fromisoformat(payload["week"]["end"])
    teacher_days_off = _teacher_days_off(payload["workload"])
    teacher_budget = _teacher_budget(payload["workload"])
    teacher_names = _teacher_names(payload["workload"])

    used_teacher: set[tuple[str, str, int]] = set()
    used_group: set[tuple[str, str, int]] = set()
    used_room: set[tuple[str, str, int]] = set()
    delivered: dict[tuple[str, str, str], int] = defaultdict(int)
    spent: dict[tuple[str, str, str, str, str], int] = defaultdict(int)
    day_periods: dict[tuple[str, str], list[int]] = defaultdict(list)

    for index, entry in enumerate(schedule["entries"], 1):
        where = f"entry {index}"
        try:
            day = date.fromisoformat(entry["date"])
        except ValueError:
            report.hard.append(f"{where}: date {entry['date']!r} is not ISO.")
            continue
        if day < start or day > end or day.weekday() == 6:
            report.hard.append(f"{where}: {entry['date']} is outside the teaching week.")
        period = entry["period"]
        if str(period) not in slots:
            report.hard.append(f"{where}: period {period} is not in the catalog.")
        room_requirements = _entry_room_requirements(payload, entry)
        online = any("онлайн" in requirement.casefold() for requirement in room_requirements)
        room = rooms.get((entry["building"], entry["room"]))
        if online and not entry["building"] and not entry["room"]:
            room = None
        elif room is None:
            report.hard.append(
                f"{where}: room {entry['building']} / {entry['room']} is not an active catalog room."
            )
        unknown = [code for code in entry["groups"] if code not in groups]
        if unknown:
            report.hard.append(f"{where}: unknown groups {unknown}.")
        headcount = sum(int(groups[code]["Численность"]) for code in entry["groups"] if code in groups)
        if room is not None and headcount > int(room["capacity"]):
            report.hard.append(f"{where}: {headcount} students exceed capacity {room['capacity']}.")
        if _needs_computer(payload, entry) and room is not None:
            if "компьютер" not in str(room["room_type"]).casefold():
                report.hard.append(f"{where}: seminar requires a computer room.")
        if any("лекцион" in requirement.casefold() for requirement in room_requirements):
            if room is not None and "лекцион" not in str(room["room_type"]).casefold():
                report.hard.append(f"{where}: a lecture room is required.")
        teacher_key = (entry["date"], period)
        if (entry["teacher_code"], *teacher_key) in used_teacher:
            report.hard.append(f"{where}: teacher {entry['teacher_code']} is double-booked.")
        used_teacher.add((entry["teacher_code"], *teacher_key))
        if (entry["building"], entry["room"], *teacher_key) in used_room:
            report.hard.append(f"{where}: room {entry['room']} is double-booked.")
        used_room.add((entry["building"], entry["room"], *teacher_key))
        for code in entry["groups"]:
            stamp = (code, entry["date"], period)
            if stamp in used_group:
                report.hard.append(f"{where}: group {code} is double-booked.")
            used_group.add(stamp)
            day_periods[(code, entry["date"])].append(period)
            delivered[(entry["subject"], entry["lesson_type"], code)] += HOURS_PER_PERIOD
        off = teacher_days_off.get(entry["teacher_code"], set())
        if day.weekday() in off:
            report.hard.append(
                f"{where}: teacher {entry['teacher_code']} is unavailable on {entry['date']}."
            )
        expected_name = teacher_names.get(entry["teacher_code"])
        if expected_name and expected_name != entry["teacher"]:
            report.hard.append(f"{where}: teacher name does not match code {entry['teacher_code']}.")
        cohorts = {
            (groups[code]["Направление"], groups[code]["Курс"])
            for code in entry["groups"]
            if code in groups
        }
        if len(cohorts) != 1:
            report.hard.append(f"{where}: groups belong to different directions or courses.")
        direction, course = next(iter(cohorts), ("", ""))
        kind = _lesson_kind(entry["lesson_type"])
        spent[
            (entry["teacher_code"], entry["subject"], kind, str(direction), str(course))
        ] += HOURS_PER_PERIOD

    for key, hours in spent.items():
        budget = teacher_budget.get(key)
        if budget is None:
            report.hard.append(
                f"teacher {key[0]} has no workload for {key[2]} «{key[1]}» "
                f"in {key[3]} course {key[4]}."
            )
        elif hours > budget:
            report.hard.append(
                f"teacher {key[0]} exceeds {key[2]} hours for «{key[1]}»: "
                f"{hours} > {budget}."
            )

    required = _required_hours(payload)
    for key, hours in required.items():
        got = delivered.get(key, 0)
        if got < hours:
            report.hard.append(
                f"{key[2]} is short of {key[1]} «{key[0]}»: {got} of {hours} hours."
            )
        elif got > hours:
            report.soft.append(
                f"{key[2]} has extra {key[1]} «{key[0]}»: {got} instead of {hours}."
            )

    for (_group, _day), periods in day_periods.items():
        ordered = sorted(periods)
        if ordered[-1] - ordered[0] + 1 > len(ordered):
            report.soft.append(f"group {_group} has a gap on {_day}.")
    return report


def _lesson_kind(label: str) -> str:
    text = label.casefold()
    if "семин" in text or "seminar" in text:
        return "seminar"
    return "lecture"


def _needs_computer(payload: dict[str, Any], entry: dict[str, Any]) -> bool:
    return any(
        "компьютер" in requirement.casefold()
        for requirement in _entry_room_requirements(payload, entry)
    )


def _entry_room_requirements(payload: dict[str, Any], entry: dict[str, Any]) -> list[str]:
    groups = {item["Код группы"]: item for item in payload["groups"]}
    entry_groups = set(entry["groups"])
    requirements = []
    for row in payload["study_plan"]:
        if row["Предмет"] != entry["subject"] or row["Вид занятия"] != entry["lesson_type"]:
            continue
        audience = str(row["Для кого"]).strip()
        if audience == "Каждая группа":
            targets = {
                code
                for code, group in groups.items()
                if group["Направление"] == row["Направление"]
                and group["Курс"] == row["Курс"]
            }
        else:
            targets = {code.strip() for code in audience.split(",") if code.strip()}
        if targets == entry_groups:
            requirements.append(str(row.get("Требования к аудитории") or ""))
    return requirements


def _teacher_days_off(workload: list[dict[str, Any]]) -> dict[str, set[int]]:
    result: dict[str, set[int]] = defaultdict(set)
    for row in workload:
        token = str(row.get("Ограничения") or "").strip().casefold()
        weekday = WEEKDAYS.get(token)
        if weekday is not None:
            result[row["Код преподавателя"]].add(weekday)
    return result


def _teacher_budget(
    workload: list[dict[str, Any]],
) -> dict[tuple[str, str, str, str, str], int]:
    budget: dict[tuple[str, str, str, str, str], int] = defaultdict(int)
    for row in workload:
        code = row["Код преподавателя"]
        subject = row["Предмет"]
        direction = str(row.get("Направление") or "")
        course = str(row.get("Курс") or "")
        budget[(code, subject, "lecture", direction, course)] += int(row["Лекции, часы"])
        budget[(code, subject, "seminar", direction, course)] += int(row["Семинары, часы"])
    return dict(budget)


def _teacher_names(workload: list[dict[str, Any]]) -> dict[str, str]:
    return {row["Код преподавателя"]: row["Преподаватель"] for row in workload}


def _required_hours(payload: dict[str, Any]) -> dict[tuple[str, str, str], int]:
    by_direction = defaultdict(list)
    for group in payload["groups"]:
        by_direction[(group["Направление"], group["Курс"])].append(group["Код группы"])
    required: dict[tuple[str, str, str], int] = defaultdict(int)
    week_number = int(payload.get("week", {}).get("number") or 1)
    week_rules = payload.get("week_rules") or []
    for row in payload["study_plan"]:
        hours = int(row["Часы"])
        audience = str(row["Для кого"]).strip()
        if audience == "Каждая группа":
            targets = by_direction[(row["Направление"], row["Курс"])]
        else:
            targets = [item.strip() for item in audience.split(",") if item.strip()]
        for code in targets:
            if any(
                str(rule.get("group")) == code
                and str(rule.get("subject")) == row["Предмет"]
                and week_number < int(rule.get("first_module_week", 1))
                for rule in week_rules
            ):
                continue
            required[(row["Предмет"], row["Вид занятия"], code)] += hours
    return dict(required)
