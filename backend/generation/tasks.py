from __future__ import annotations

from datetime import date

from celery import shared_task

from .pipeline import generate_week_from_database


@shared_task
def test_generate_base_schedule(
    source_name: str = "base-template.xlsx",
    model_key: str | None = None,
    module_number: int = 1,
    academic_year: int = 2025,
    week_start: str | None = None,
) -> str:
    del source_name
    parsed_week = date.fromisoformat(week_start) if week_start else None
    schedule = generate_week_from_database(
        model_key=model_key,
        module_number=module_number,
        academic_year=academic_year,
        week_start=parsed_week,
    )
    return str(schedule.pk)
