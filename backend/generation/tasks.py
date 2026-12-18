from __future__ import annotations

from datetime import date

from celery import shared_task

from schedules.models.schedule import KindChoice

from .payload import DEFAULT_ACADEMIC_YEAR, DEFAULT_MODULE_NUMBER
from .pipeline import generate_week_from_database


@shared_task
def test_generate_base_schedule(
    source_name: str = "base-template.xlsx",
    model_key: str | None = None,
    module_number: int = DEFAULT_MODULE_NUMBER,
    academic_year: int = DEFAULT_ACADEMIC_YEAR,
    week_start: str | None = None,
    kind: str = KindChoice.WEEKLY,
) -> str:
    del source_name
    parsed_week = date.fromisoformat(week_start) if week_start else None
    schedule = generate_week_from_database(
        model_key=model_key,
        module_number=module_number,
        academic_year=academic_year,
        week_start=parsed_week,
        kind=kind,
    )
    return str(schedule.pk)
