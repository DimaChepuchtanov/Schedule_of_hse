from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from uuid import uuid4

from schedules.services.editor_xlsx import write_editor_workbook

DAY_NAMES = (
    "Понедельник",
    "Вторник",
    "Среда",
    "Четверг",
    "Пятница",
    "Суббота",
    "Воскресенье",
)


def solver_result_to_editor_xlsx(
    payload: dict[str, Any],
    solver_result: dict[str, Any],
    *,
    revision: int,
    note: str = "",
) -> bytes:
    week = payload["week"]
    start = date.fromisoformat(str(week["start"]))
    end = date.fromisoformat(str(week["end"]))
    courses: dict[str, list[str]] = {}
    for row in payload["groups"]:
        name = f"{row['Направление']}, курс {row['Курс']}"
        code = str(row["Код группы"])
        courses.setdefault(name, [])
        if code not in courses[name]:
            courses[name].append(code)
    group_course = {
        str(row["Код группы"]): f"{row['Направление']}, курс {row['Курс']}"
        for row in payload["groups"]
    }
    days = [
        {
            "date": (start + timedelta(days=offset)).isoformat(),
            "name": DAY_NAMES[(start + timedelta(days=offset)).weekday()],
        }
        for offset in range((end - start).days + 1)
        if (start + timedelta(days=offset)).weekday() < 6
    ]
    times = [
        {
            "period": int(slot["number"]),
            "start": str(slot["starts_at"]),
            "end": str(slot["ends_at"]),
        }
        for slot in payload["time_slots"]
    ]
    entries = []
    for item in solver_result.get("schedule", {}).get("entries") or []:
        groups = [str(code) for code in item.get("groups") or []]
        course = group_course.get(groups[0], "Курс") if groups else "Курс"
        teacher = str(item.get("teacher") or "")
        building = str(item.get("building") or "")
        room = str(item.get("room") or "")
        subject = str(item.get("subject") or "")
        lesson_type = str(item.get("lesson_type") or "")
        raw = item.get("raw") or f"{subject} ({lesson_type})\n\n{teacher}"
        entries.append(
            {
                "id": str(uuid4()),
                "course": course,
                "date": str(item["date"]),
                "period": int(item["period"]),
                "raw": str(raw),
                "teachers": [teacher] if teacher else [],
                "room": room,
                "building": building,
                "subgroup": str(item.get("subgroup") or ""),
                "groups": groups,
            }
        )
    if not entries:
        raise ValueError("Солвер не поставил ни одного занятия.")
    return write_editor_workbook(
        {
            "week": {
                "start": start.isoformat(),
                "end": end.isoformat(),
                "number": int(week.get("number") or 1),
                "revision": revision,
            },
            "note": note,
            "courses": [{"name": name, "groups": groups} for name, groups in courses.items()],
            "days": days,
            "times": times,
            "entries": entries,
        }
    )
