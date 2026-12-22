from __future__ import annotations

import json
import re
from typing import Any

from .exceptions import GenerationError

ENTRY_FIELDS = (
    "date",
    "period",
    "groups",
    "subject",
    "lesson_type",
    "teacher_code",
    "teacher",
    "building",
    "room",
)


_COMPLETE_KEYS = ("changes", "assignments", "entries", "unscheduled")
_STRAY_QUOTE_AFTER_NUMBER = re.compile(r":\s*(\d+)\"(\s*[,}\]])")


def extract_json(text: str) -> dict[str, Any]:
    blob = _unwrap_fence((text or "").strip())
    blob = _STRAY_QUOTE_AFTER_NUMBER.sub(r": \1\2", blob)
    decoder = json.JSONDecoder()
    fallback: dict[str, Any] | None = None
    for index, character in enumerate(blob):
        if character not in "{[":
            continue
        try:
            payload, _end = decoder.raw_decode(blob[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(payload, list):
            return {"changes": payload, "unscheduled": []}
        if not isinstance(payload, dict):
            continue
        if any(key in payload for key in _COMPLETE_KEYS):
            return payload
        if fallback is None:
            fallback = payload
    if fallback is not None:
        return fallback
    raise GenerationError("The model did not return a JSON object.")


def _unwrap_fence(blob: str) -> str:
    if not blob.startswith("```"):
        return blob
    rest = blob[3:]
    if rest[:4].lower() == "json":
        rest = rest[4:]
    rest = rest.lstrip("\r\n")
    if rest.endswith("```"):
        rest = rest[:-3].rstrip()
    return rest


def normalize_schedule(payload: dict[str, Any]) -> dict[str, Any]:
    entries = payload.get("entries") or []
    leftover = payload.get("unscheduled") or []
    if not isinstance(entries, list) or not isinstance(leftover, list):
        raise GenerationError("JSON must contain lists «entries» and «unscheduled».")
    clean_entries = []
    for index, item in enumerate(entries, 1):
        if not isinstance(item, dict):
            raise GenerationError(f"entries[{index}] must be an object.")
        missing = [field for field in ENTRY_FIELDS if field not in item]
        if missing:
            raise GenerationError(f"entries[{index}] is missing: {', '.join(missing)}.")
        groups = item["groups"]
        if (
            not isinstance(groups, list)
            or not groups
            or not all(isinstance(g, str) and g for g in groups)
        ):
            raise GenerationError(f"entries[{index}].groups must be a non-empty list of strings.")
        try:
            period = int(item["period"])
        except (TypeError, ValueError) as error:
            raise GenerationError(f"entries[{index}].period must be an integer.") from error
        clean_entries.append(
            {
                "date": str(item["date"]).strip(),
                "period": period,
                "groups": [str(group).strip() for group in groups],
                "subject": str(item["subject"]).strip(),
                "lesson_type": str(item["lesson_type"]).strip(),
                "teacher_code": str(item["teacher_code"]).strip(),
                "teacher": str(item["teacher"]).strip(),
                "building": str(item["building"]).strip(),
                "room": str(item["room"]).strip(),
            }
        )
    return {"entries": clean_entries, "unscheduled": leftover}


_CHANGE_KEYS = (
    "changes",
    "updates",
    "patches",
    "amendments",
    "assignments",
    "правки",
    "изменения",
)
_UNSCHEDULED_KEYS = (
    "unscheduled",
    "unassigned",
    "skipped",
    "dropped",
    "нераспределенные",
    "нераспределённые",
)


def normalize_amendment_payload(payload: dict[str, Any]) -> dict[str, Any]:
    found = _extract_amendment_fields(payload)
    if found is None:
        keys = ", ".join(sorted(payload)) or "(empty object)"
        preview = json.dumps(payload, ensure_ascii=False)[:500]
        raise GenerationError(
            f"Model JSON must contain a list of changes. Got keys: {keys}. Preview: {preview}"
        )
    changes, unscheduled = found
    return {"changes": changes, "unscheduled": unscheduled}


def _extract_amendment_fields(
    payload: dict[str, Any], *, depth: int = 0
) -> tuple[list[Any], list[Any]] | None:
    if depth > 3:
        return None
    changes = _first_list(payload, _CHANGE_KEYS)
    unscheduled = _first_list(payload, _UNSCHEDULED_KEYS)
    if changes is not None:
        return changes, unscheduled or []
    if "block_id" in payload:
        return [payload], unscheduled or []
    for value in payload.values():
        if isinstance(value, dict):
            nested = _extract_amendment_fields(value, depth=depth + 1)
            if nested is not None:
                return nested
        if isinstance(value, list) and value and all(isinstance(item, dict) for item in value):
            if any("block_id" in item for item in value if isinstance(item, dict)):
                return value, unscheduled or []
    return None


def _first_list(payload: dict[str, Any], names: tuple[str, ...]) -> list[Any] | None:
    lookup = {str(key).casefold(): value for key, value in payload.items()}
    for name in names:
        value = lookup.get(name.casefold())
        if isinstance(value, list):
            return value
    return None
