from __future__ import annotations

from collections.abc import Iterable

from sources.models import  University, Building, Room, TimeSlot, AcademicModule


def get_current_module(number: int, academic_year: int) -> dict[str, str]:
    return AcademicModule.objects.get_date_of_module(number=number, academic_year=academic_year)