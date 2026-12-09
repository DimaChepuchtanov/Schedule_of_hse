from __future__ import annotations

from typing import Any

from celery import shared_task

from generation.repository.get import get_building, get_university
from schedules.models import Schedule


@shared_task
def test_generate_base_schedule() -> str:
    sources: dict[str, Any] = {
        "unvirsity": get_university(),
        "building": get_building()
    }

    # Получение данных из файла, который загрузили
    
    # Отправление данных в OR-tools

    # Отправление данных в ИИ
    