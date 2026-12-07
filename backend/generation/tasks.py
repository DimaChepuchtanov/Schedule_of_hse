from __future__ import annotations

from typing import Any

from project_manage.settings.components import CELERY


@CELERY.task
def generate_scedules(*args: Any, **kwargs: Any):
    pass