from __future__ import annotations

import json
from datetime import date

from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST

from resources.persist import import_snapshot

from .catalog import list_models_for_ui, resolve_model
from .exceptions import GenerationError
from .pipeline import active_model_key, set_active_model_key
from .tasks import test_generate_base_schedule


def _json(data: dict, *, status: int = 200) -> JsonResponse:
    return JsonResponse(data, status=status, json_dumps_params={"ensure_ascii": False})


@require_GET
def generation_settings(request: HttpRequest) -> JsonResponse:
    if not request.user.is_authenticated:
        return _json({"detail": "Войдите, чтобы настроить генерацию."}, status=401)
    return _json(
        {
            "model": active_model_key(),
            "models": list_models_for_ui(),
            "import": import_snapshot(),
        }
    )


@require_POST
@csrf_protect
def update_generation_settings(request: HttpRequest) -> JsonResponse:
    if not request.user.is_authenticated:
        return _json({"detail": "Войдите, чтобы настроить генерацию."}, status=401)
    try:
        body = json.loads(request.body.decode("utf-8") or "{}")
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
        body = json.loads(request.body.decode("utf-8") or "{}")
        model_key = str(body.get("model") or "").strip() or None
        if model_key:
            resolve_model(model_key)
            set_active_model_key(model_key)
        week_raw = str(body.get("week_start") or "").strip()
        week_start = date.fromisoformat(week_raw) if week_raw else None
        module_number = int(body.get("module_number") or 1)
        academic_year = int(body.get("academic_year") or 2025)
    except (GenerationError, json.JSONDecodeError, UnicodeDecodeError, ValueError) as error:
        return _json({"detail": str(error)}, status=400)
    task = test_generate_base_schedule.delay(
        model_key=model_key,
        module_number=module_number,
        academic_year=academic_year,
        week_start=week_start.isoformat() if week_start else None,
    )
    return _json(
        {
            "task_id": task.id,
            "message": "Генерация запущена. Готовая неделя появится в истории расписаний.",
            "model": model_key or active_model_key(),
        }
    )
