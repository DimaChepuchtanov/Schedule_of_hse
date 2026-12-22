from __future__ import annotations

from typing import Any

from django.db import transaction

from .models import StudyGroup, StudyPlanRow, TeacherWorkload


def persist_import(payload: dict[str, list[dict[str, str]]], data_type: str) -> None:
    with transaction.atomic():
        if data_type == "directions":
            StudyGroup.objects.all().delete()
            StudyPlanRow.objects.all().delete()
            StudyGroup.objects.bulk_create(
                [
                    StudyGroup(
                        direction=row["Направление"],
                        course=int(row["Курс"]),
                        code=row["Код группы"],
                        subgroup=row.get("Код подгруппы") or "",
                        size=int(row["Численность"]),
                    )
                    for row in payload.get("groups") or []
                ]
            )
            StudyPlanRow.objects.bulk_create(
                [
                    StudyPlanRow(
                        subject=row["Предмет"],
                        direction=row["Направление"],
                        course=int(row["Курс"]),
                        lesson_type=row["Вид занятия"],
                        audience=row["Для кого"],
                        hours=int(row["Часы"]),
                        room_requirement=row.get("Требования к аудитории") or "",
                    )
                    for row in payload.get("study_plan") or []
                ]
            )
        elif data_type == "workload":
            TeacherWorkload.objects.all().delete()
            TeacherWorkload.objects.bulk_create(
                [
                    TeacherWorkload(
                        subject=row["Предмет"],
                        teacher_code=row["Код преподавателя"],
                        teacher_name=row["Преподаватель"],
                        lecture_hours=int(row["Лекции, часы"]),
                        seminar_hours=int(row["Семинары, часы"]),
                        restrictions=row.get("Ограничения") or "",
                        direction=row["Направление"],
                        course=int(row["Курс"]),
                    )
                    for row in payload.get("workload") or []
                ]
            )
        else:
            raise ValueError(f"Unknown import type: {data_type}")


def import_snapshot() -> dict[str, Any]:
    return {
        "groups": StudyGroup.objects.count(),
        "study_plan": StudyPlanRow.objects.count(),
        "workload": TeacherWorkload.objects.count(),
    }
