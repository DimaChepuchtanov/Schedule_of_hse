from __future__ import annotations

from collections.abc import Iterable

from sources.models import  University, Building, Room, TimeSlot, AcademicModule
from generation.dto import TimeSlot as TimeSlotSerialization


def get_time_slots() -> dict[str, dict]:
    time_slots = TimeSlot.objects.all()

    return {
        slot.number: {
            "start_at": slot.starts_at,
            "end_at": slot.ends_at
        } 
        for slot in time_slots
    }


def get_current_module(number: int, academic_year: int) -> dict[str, str]:
    time_slots = AcademicModule.objects.get_date_of_module(number=number, academic_year=academic_year)

    return {"start_at": time_slots.starts_on, "end_at": time_slots.ends_on}


def get_building():
    return Room.objects.all()