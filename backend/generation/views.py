from __future__ import annotations

import json
from datetime import date, timedelta

from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from resources.persist import import_snapshot
from schedules.models.schedule import KindChoice
from sources.models import AcademicModule

from .catalog import list_models_for_ui
from .exceptions import GenerationError
from .notifications import notification_ticket
from .payload import (
    DEFAULT_ACADEMIC_YEAR,
    DEFAULT_MODULE_NUMBER,
    get_generation_module,
    module_week_bounds,
    validate_week_start,
)
from .pipeline import (
    PUBLISHED_BASE_REQUIRED,
    active_model_key,
    base_schedule_status,
    set_active_model_key,
    validate_generation_kind,
)
from .tasks import test_generate_base_schedule


def _json(data: dict, *, status: int = 200) -> JsonResponse:
    return JsonResponse(
        data,
        status=status,
        json_dumps_params={"ensure_ascii": False},
        headers={"Cache-Control": "no-store"},
    )


def _body(request: HttpRequest) -> dict:
    body = json.loads(request.body.decode("utf-8") or "{}")
    if not isinstance(body, dict):
        raise GenerationError("Ожидается объект JSON.")
    return body


def _period(module: AcademicModule) -> dict:
    first_monday, _ = module_week_bounds(module)
    return {
        "module_number": module.number,
        "academic_year": module.academic_year,
        "weeks": [
            first_monday + timedelta(days=offset)
            for offset in range(0, (module.ends_on - first_monday).days + 1, 7)
        ],
    }


@require_GET
def generation_settings(request: HttpRequest) -> JsonResponse:
    if not request.user.is_authenticated:
        return _json({"detail": "Войдите, чтобы настроить генерацию."}, status=401)
    module = AcademicModule.objects.get_date_of_module(DEFAULT_MODULE_NUMBER, DEFAULT_ACADEMIC_YEAR)
    return _json(
        {
            "model": active_model_key(),
            "models": list_models_for_ui(),
            "import": import_snapshot(),
            "period": _period(module) if module else None,
            "base_schedule_status": base_schedule_status(module) if module else "missing",
        }
    )


@require_POST
@csrf_protect
def update_generation_settings(request: HttpRequest) -> JsonResponse:
    if not request.user.is_authenticated:
        return _json({"detail": "Войдите, чтобы настроить генерацию."}, status=401)
    try:
        body = _body(request)
        model_key = str(body.get("model") or "").strip()
        if not model_key:
            raise GenerationError("Передайте поле model.")
        saved = set_active_model_key(model_key)
    except (GenerationError, json.JSONDecodeError, UnicodeDecodeError) as error:
        return _json({"detail": str(error)}, status=400)
    return _json({"model": saved, "models": list_models_for_ui()})


@require_POST
@csrf_protect
def run_generation(request: HttpRequest) -> JsonResponse:
    if not request.user.is_authenticated:
        return _json({"detail": "Войдите, чтобы запустить генерацию."}, status=401)
    try:
        body = _body(request)
        kind = str(body.get("kind", KindChoice.WEEKLY)).strip().upper()
        model_key = str(body.get("model") or "").strip() or None
        week_raw = str(body.get("week_start") or "").strip()
        week_start = date.fromisoformat(week_raw) if week_raw else None
        validate_generation_kind(kind, week_start)
        module_number = int(body.get("module_number") or DEFAULT_MODULE_NUMBER)
        academic_year = int(body.get("academic_year") or DEFAULT_ACADEMIC_YEAR)
        module = get_generation_module(module_number, academic_year)
        if week_start is not None:
            validate_week_start(module, week_start)
        if kind == KindChoice.WEEKLY:
            status = base_schedule_status(module)
            if status != "published":
                return _json(
                    {"detail": PUBLISHED_BASE_REQUIRED, "base_schedule_status": status},
                    status=409,
                )
        if model_key:
            model_key = set_active_model_key(model_key)
    except (TypeError, ValueError, OverflowError) as error:
        return _json({"detail": str(error)}, status=400)
    task = test_generate_base_schedule.delay(
        model_key=model_key,
        module_number=module_number,
        academic_year=academic_year,
        week_start=week_start.isoformat() if week_start else None,
        kind=kind,
    )
    return _json(
        {
            "task_id": task.id,
            "notification_ticket": notification_ticket(task.id, request.user.pk),
            "message": "Генерация запущена. Черновик появится в истории расписаний.",
            "model": model_key or active_model_key(),
            "kind": kind,
        }
    )
