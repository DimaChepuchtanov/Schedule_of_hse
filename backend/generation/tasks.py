from __future__ import annotations

from typing import Any

from celery import shared_task


@shared_task
def ping_generation() -> str:
    return "pong"