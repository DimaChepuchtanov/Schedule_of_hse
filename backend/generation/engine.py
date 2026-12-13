from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .catalog import ModelSpec, resolve_model
from .exceptions import GenerationError
from .parsing import extract_json, normalize_schedule
from .prompts import SYSTEM_PROMPT, user_prompt
from .providers import ChatClient, ChatResult
from .scoring import ScoreReport, evaluate


@dataclass
class GenerationResult:
    model: ModelSpec
    reply: ChatResult
    schedule: dict[str, Any]
    report: ScoreReport

    def as_dict(self) -> dict[str, Any]:
        return {
            "model": self.model.key,
            "provider": self.model.provider,
            "upstream_model": self.reply.model,
            "usage": self.reply.usage,
            "schedule": self.schedule,
            "report": self.report.as_dict(),
        }


def generate_schedule(
    payload: dict[str, Any],
    *,
    model: str | None = None,
    client: ChatClient | None = None,
) -> GenerationResult:
    _validate_payload(payload)
    spec = resolve_model(model)
    chat = client or ChatClient()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt(payload)},
    ]
    reply = chat.complete(spec, messages)
    schedule = normalize_schedule(extract_json(reply.text))
    return GenerationResult(
        model=spec,
        reply=reply,
        schedule=schedule,
        report=evaluate(payload, schedule),
    )


def _validate_payload(payload: dict[str, Any]) -> None:
    required = ("week", "groups", "study_plan", "workload", "rooms", "time_slots")
    missing = [name for name in required if name not in payload]
    if missing:
        raise GenerationError("Generation payload is missing: " + ", ".join(missing) + ".")
    if not payload["groups"] or not payload["study_plan"] or not payload["workload"]:
        raise GenerationError("groups, study_plan and workload must not be empty.")
    if not payload["rooms"] or not payload["time_slots"]:
        raise GenerationError("rooms and time_slots must not be empty.")
    week = payload["week"]
    if not week.get("start") or not week.get("end"):
        raise GenerationError("week.start and week.end are required.")
