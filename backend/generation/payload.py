from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from resources.models import StudyGroup, StudyPlanRow, TeacherWorkload
from sources.models import AcademicModule, Room, TimeSlot

from .exceptions import GenerationError

DEFAULT_MODULE_NUMBER = 1
DEFAULT_ACADEMIC_YEAR = 2025

ROOM_TYPE_LABELS = {
    "computer": "Компьютерный класс",
    "lector": "Лекционная",
    "other": "Обычная",
}


def module_week_bounds(module: AcademicModule) -> tuple[date, date]:
    monday = module.starts_on - timedelta(days=module.starts_on.weekday())
    return monday, monday + timedelta(days=6)


def get_generation_module(module_number: int, academic_year: int) -> AcademicModule:
    module = AcademicModule.objects.get_date_of_module(module_number, academic_year)
    if module is None:
        raise GenerationError(
            f"Не найден учебный модуль {module_number} за {academic_year}/{academic_year + 1}."
        )
    return module


def validate_week_start(module: AcademicModule, week_start: date) -> None:
    if week_start.weekday() != 0:
        raise GenerationError("Выберите понедельник учебной недели.")
    first_monday, _ = module_week_bounds(module)
    if not first_monday <= week_start <= module.ends_on:
        raise GenerationError("Выберите неделю в пределах учебного модуля.")


def build_solver_payload(
    *,
    module_number: int = DEFAULT_MODULE_NUMBER,
    academic_year: int = DEFAULT_ACADEMIC_YEAR,
    week_start: date | None = None,
) -> tuple[AcademicModule, dict[str, Any]]:
    module = get_generation_module(module_number, academic_year)
    first_monday, _ = module_week_bounds(module)
    monday = week_start or first_monday
    validate_week_start(module, monday)
    sunday = monday + timedelta(days=6)

    groups = list(StudyGroup.objects.all())
    plan = list(StudyPlanRow.objects.all())
    workload = list(TeacherWorkload.objects.all())
    if not groups or not plan or not workload:
        raise GenerationError(
            "В базе нет полного набора исходных данных. "
            "Сначала импортируйте направления (группы и учебный план) и нагрузку."
        )

    rooms = []
    for room in Room.objects.select_related("building").filter(is_active=True):
        room_type = str(room.room_type)
        rooms.append(
            {
                "building": room.building.name,
                "number": room.number,
                "capacity": room.capacity,
                "room_type": ROOM_TYPE_LABELS.get(room_type, room_type),
                "is_active": True,
            }
        )
    slots = [
        {
            "number": slot.number,
            "starts_at": slot.starts_at.strftime("%H:%M"),
            "ends_at": slot.ends_at.strftime("%H:%M"),
        }
        for slot in TimeSlot.objects.all().order_by("number")
    ]
    if not rooms or not slots:
        raise GenerationError("В справочниках нет аудиторий или пар.")

    payload = {
        "week": {
            "start": monday.isoformat(),
            "end": sunday.isoformat(),
            "number": (monday - first_monday).days // 7 + 1,
        },
        "groups": [
            {
                "Направление": row.direction,
                "Курс": str(row.course),
                "Код группы": row.code,
                "Код подгруппы": row.subgroup,
                "Численность": str(row.size),
            }
            for row in groups
        ],
        "study_plan": [
            {
                "Предмет": row.subject,
                "Направление": row.direction,
                "Курс": str(row.course),
                "Вид занятия": row.lesson_type,
                "Для кого": row.audience,
                "Часы": str(row.hours),
                "Требования к аудитории": row.room_requirement,
            }
            for row in plan
        ],
        "workload": [
            {
                "Предмет": row.subject,
                "Код преподавателя": row.teacher_code,
                "Преподаватель": row.teacher_name,
                "Лекции, часы": str(row.lecture_hours),
                "Семинары, часы": str(row.seminar_hours),
                "Ограничения": row.restrictions,
                "Направление": row.direction,
                "Курс": str(row.course),
            }
            for row in workload
        ],
        "rooms": rooms,
        "time_slots": slots,
        "week_rules": [],
        "computer_rooms": [
            {"building": building, "number": number, "room_type": "Компьютерный класс"}
            for building, number in (
                ("Корпус 1", "202"),
                ("Корпус 1", "301"),
                ("Корпус 2", "210"),
            )
        ],
        "constraints": _constraints_from_workload(workload),
    }
    return module, payload


def _constraints_from_workload(workload: list[TeacherWorkload]) -> list[dict[str, str]]:
    seen: set[tuple[str, str]] = set()
    notes = []
    for row in workload:
        text = (row.restrictions or "").strip()
        if not text:
            continue
        key = (row.teacher_code, text)
        if key in seen:
            continue
        seen.add(key)
        notes.append(
            {
                "id": f"c-{row.teacher_code}",
                "text": text,
                "teacher_code": row.teacher_code,
            }
        )
    return notes
