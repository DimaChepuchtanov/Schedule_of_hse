from __future__ import annotations

import json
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


def extract_json(text: str) -> dict[str, Any]:
    blob = (text or "").strip()
    if blob.startswith("```"):
        blob = blob.strip("`")
        if blob.lower().startswith("json"):
            blob = blob[4:].strip()
    decoder = json.JSONDecoder()
    for index, character in enumerate(blob):
        if character != "{":
            continue
        try:
            payload, _end = decoder.raw_decode(blob[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            return payload
    raise GenerationError("The model did not return a JSON object.")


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
        if not isinstance(groups, list) or not groups or not all(isinstance(g, str) and g for g in groups):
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
