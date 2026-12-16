from __future__ import annotations

from datetime import date
from hashlib import sha256
from typing import Any

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Max

from project_manage.settings.config import Config
from schedules.models.schedule import KindChoice, Schedule

from .catalog import resolve_model
from .exceptions import GenerationError
from .export import solver_result_to_editor_xlsx
from .models import GenerationSettings
from .parsing import extract_json, normalize_amendment_payload
from .payload import build_solver_payload
from .providers import ChatClient
from .reference_week import (
    apply_safe_amendments,
    build_amendment_messages,
    validate_reference_week_response,
)
from .solver import solve_schedule


def active_model_key() -> str:
    stored = GenerationSettings.objects.filter(pk=1).first()
    if stored and stored.model_key.strip():
        return stored.model_key.strip()
    return Config.GENERATION_MODEL or "gigachat:GigaChat-2-Max"


def set_active_model_key(model_key: str) -> str:
    spec = resolve_model(model_key)
    settings, _created = GenerationSettings.objects.get_or_create(pk=1)
    settings.model_key = spec.key
    settings.save(update_fields=["model_key"])
    return spec.key


def generate_week_from_database(
    *,
    model_key: str | None = None,
    module_number: int = 1,
    academic_year: int = 2025,
    week_start: date | None = None,
) -> Schedule:
    module, payload = build_solver_payload(
        module_number=module_number,
        academic_year=academic_year,
        week_start=week_start,
    )
    solver_result = solve_schedule(payload)
    selected_key = model_key or active_model_key()
    spec = resolve_model(selected_key)
    note = f"OR-Tools {solver_result.get('status')}"
    if spec.provider != "solver" and _has_notes(payload):
        try:
            solver_result = _amend_solver_week(payload, solver_result, spec)
            note = f"{note}; правки {spec.key}"
        except GenerationError as error:
            note = f"{note}; правки {spec.key} не применились ({_short_amend_error(error)})"
    with transaction.atomic():
        module = type(module).objects.select_for_update().get(pk=module.pk)
        monday = date.fromisoformat(str(payload["week"]["start"]))
        versions = Schedule.objects.filter(
            module=module, kind=KindChoice.WEEKLY, week_start=monday
        )
        last_revision = versions.aggregate(last=Max("revision"))["last"]
        revision = (last_revision or 0) + 1
        xlsx_bytes = solver_result_to_editor_xlsx(
            payload, solver_result, revision=revision, note=note
        )
        schedule = Schedule(
            kind=KindChoice.WEEKLY,
            week_start=monday,
            module=module,
            revision=revision,
            checksum=sha256(xlsx_bytes).hexdigest(),
        )
        schedule.xlsx_file.save(
            "generated-week.xlsx",
            ContentFile(xlsx_bytes),
            save=False,
        )
        schedule.save(force_insert=True)
    return schedule


def _short_amend_error(error: GenerationError) -> str:
    text = str(error)
    if "сертификат GigaChat" in text or "CERTIFICATE_VERIFY_FAILED" in text:
        return "нет доверенного сертификата GigaChat (GIGACHAT_CA_BUNDLE)"
    return text[:180]


def _has_notes(payload: dict[str, Any]) -> bool:
    return any(str(row.get("Ограничения") or "").strip() for row in payload.get("workload") or [])


def _amend_solver_week(
    payload: dict[str, Any],
    solver_result: dict[str, Any],
    spec: Any,
) -> dict[str, Any]:
    entries = list(solver_result.get("schedule", {}).get("entries") or [])
    if not entries:
        return solver_result
    blocks = []
    assignments = []
    for index, entry in enumerate(entries):
        block_id = f"e{index}"
        blocks.append(
            {
                "id": block_id,
                "groups": list(entry.get("groups") or []),
                "components": [
                    {
                        "subject": entry.get("subject") or "",
                        "lesson_type": entry.get("lesson_type") or "",
                        "teachers": [
                            {
                                "code": entry.get("teacher_code") or "",
                                "name": entry.get("teacher") or "",
                            }
                        ],
                        "room": {
                            "building": entry.get("building") or "",
                            "number": entry.get("room") or "",
                        },
                        "subgroup": entry.get("subgroup") or "",
                    }
                ],
            }
        )
        assignments.append(
            {
                "block_id": block_id,
                "date": entry["date"],
                "period": int(entry["period"]),
                "building": entry.get("building") or "",
                "room": entry.get("room") or "",
            }
        )
    dataset = {
        **payload,
        "lesson_blocks": blocks,
        "constraints": payload.get("constraints") or [],
    }
    metadata = {
        "reference_period": {
            "start": payload["week"]["start"],
            "end": payload["week"]["end"],
        }
    }
    messages = build_amendment_messages(metadata, dataset, assignments)
    reply = ChatClient(timeout_seconds=240).complete(spec, messages, max_tokens=8192)
    parsed = extract_json(reply.text)
    normalized = normalize_amendment_payload(parsed)
    applied = apply_safe_amendments(metadata, dataset, assignments, normalized["changes"])
    validation = validate_reference_week_response(
        dataset,
        metadata,
        {
            "assignments": applied["assignments"],
            "unscheduled": list(normalized["unscheduled"]),
        },
        room_overrides=applied["room_overrides"],
        check_notes=False,
    )
    if not validation["valid"]:
        raise GenerationError(
            "Модель вернула правки с конфликтами: " + "; ".join(validation["issues"][:5])
        )
    by_id = {item["block_id"]: item for item in applied["assignments"]}
    updated_entries = []
    for index, entry in enumerate(entries):
        placed = by_id[f"e{index}"]
        updated_entries.append(
            {
                **entry,
                "date": placed["date"],
                "period": int(placed["period"]),
                "building": placed.get("building") or entry.get("building") or "",
                "room": placed.get("room") or entry.get("room") or "",
            }
        )
    solver_result = dict(solver_result)
    solver_result["schedule"] = {
        **(solver_result.get("schedule") or {}),
        "entries": updated_entries,
    }
    solver_result["amend_model"] = spec.key
    return solver_result
