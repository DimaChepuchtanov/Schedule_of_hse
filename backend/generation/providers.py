from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from project_manage.settings.config import Config

from .catalog import ModelSpec
from .exceptions import GenerationError


@dataclass(frozen=True)
class ChatResult:
    text: str
    model: str
    usage: dict[str, Any]


class ChatClient:
    timeout_seconds = 90

    def complete(self, spec: ModelSpec, messages: list[dict[str, str]]) -> ChatResult:
        key = self._api_key(spec)
        payload = {
            "model": spec.model_id,
            "temperature": 0,
            "messages": messages,
        }
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        if spec.provider == "openrouter":
            headers["HTTP-Referer"] = "http://127.0.0.1:8000"
            headers["X-Title"] = "Schedule HSE"
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(spec.api_url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise GenerationError(
                f"{spec.key} returned HTTP {error.code}: {detail[:500]}"
            ) from error
        except urllib.error.URLError as error:
            raise GenerationError(f"{spec.key} is unreachable: {error.reason}") from error
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as error:
            raise GenerationError(f"{spec.key} returned non-JSON.") from error
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise GenerationError(f"{spec.key} response has no message content.") from error
        if not isinstance(text, str) or not text.strip():
            raise GenerationError(f"{spec.key} returned an empty message.")
        return ChatResult(text=text, model=str(data.get("model") or spec.model_id), usage=data.get("usage") or {})

    def _api_key(self, spec: ModelSpec) -> str:
        if spec.provider == "openrouter":
            key = Config.OPENROUTER_API_KEY
            if not key:
                raise GenerationError("Set OPENROUTER_API_KEY in .env.")
            return key
        if spec.provider == "openai":
            key = Config.OPENAI_API_KEY
            if not key:
                raise GenerationError("Set OPENAI_API_KEY in .env.")
            return key
        raise GenerationError(f"Unsupported provider {spec.provider}.")
