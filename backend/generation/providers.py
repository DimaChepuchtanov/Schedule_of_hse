from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from project_manage.settings.config import Config

from .catalog import ModelSpec
from .exceptions import GenerationError

GIGACHAT_OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"


def _gigachat_network_error(where: str, reason: object) -> str:
    text = str(reason)
    lowered = text.casefold()
    if "certificate_verify_failed" in lowered or "certificate verify failed" in lowered:
        return (
            f"{where}: сертификат GigaChat не принят. "
            "Укажите в .env путь GIGACHAT_CA_BUNDLE к сертификату НУЦ Минцифры."
        )
    return f"{where} is unreachable: {reason}"


@dataclass(frozen=True)
class ChatResult:
    text: str
    model: str
    usage: dict[str, Any]


class ChatClient:
    timeout_seconds = 90

    def __init__(self, *, timeout_seconds: int | None = None) -> None:
        if timeout_seconds is not None:
            self.timeout_seconds = timeout_seconds
        self._gigachat_token = ""
        self._gigachat_token_expires_at = 0.0

    def complete(
        self,
        spec: ModelSpec,
        messages: list[dict[str, str]],
        *,
        max_tokens: int | None = None,
    ) -> ChatResult:
        if spec.provider == "cursor":
            return self._cursor_complete(spec, messages)
        payload = {
            "model": spec.model_id,
            "temperature": 0,
            "messages": messages,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if spec.provider == "gigachat":
            headers["Authorization"] = f"Bearer {self._gigachat_access_token()}"
        else:
            headers["Authorization"] = f"Bearer {self._api_key(spec)}"
        if spec.provider == "openrouter":
            headers["HTTP-Referer"] = "http://127.0.0.1:8000"
            headers["X-Title"] = "Schedule HSE"
        body = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(spec.api_url, data=body, headers=headers, method="POST")
        context = self._gigachat_ssl_context() if spec.provider == "gigachat" else None
        try:
            with urllib.request.urlopen(
                request, timeout=self.timeout_seconds, context=context
            ) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise GenerationError(
                f"{spec.key} returned HTTP {error.code}: {detail[:500]}"
            ) from error
        except urllib.error.URLError as error:
            raise GenerationError(_gigachat_network_error(spec.key, error.reason)) from error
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
        return ChatResult(
            text=text, model=str(data.get("model") or spec.model_id), usage=data.get("usage") or {}
        )

    def _gigachat_access_token(self) -> str:
        now = time.time()
        if self._gigachat_token and now < self._gigachat_token_expires_at - 60:
            return self._gigachat_token

        credentials = Config.GIGACHAT_API_KEY
        if not credentials:
            raise GenerationError("Set GIGACHAT_API_KEY in .env.")

        scope = Config.GIGACHAT_SCOPE or "GIGACHAT_API_PERS"
        request = urllib.request.Request(
            GIGACHAT_OAUTH_URL,
            data=urlencode({"scope": scope}).encode("ascii"),
            headers={
                "Authorization": f"Basic {credentials}",
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "RqUID": str(uuid.uuid4()),
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(
                request,
                timeout=self.timeout_seconds,
                context=self._gigachat_ssl_context(),
            ) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise GenerationError(
                f"GigaChat token request returned HTTP {error.code}: {detail[:500]}"
            ) from error
        except urllib.error.URLError as error:
            raise GenerationError(_gigachat_network_error("GigaChat token endpoint", error.reason)) from error

        try:
            data = json.loads(raw)
            token = data["access_token"]
        except (json.JSONDecodeError, KeyError, TypeError) as error:
            raise GenerationError("GigaChat token response is invalid.") from error
        if not isinstance(token, str) or not token.strip():
            raise GenerationError("GigaChat token response has no access token.")

        expires_at = data.get("expires_at")
        if isinstance(expires_at, (int, float)):
            expiry = float(expires_at)
            if expiry > 10_000_000_000:
                expiry /= 1000
        else:
            expiry = now + 29 * 60
        if expiry <= now:
            expiry = now + 29 * 60

        self._gigachat_token = token
        self._gigachat_token_expires_at = expiry
        return token

    @staticmethod
    def _gigachat_ssl_context() -> ssl.SSLContext:
        try:
            context = ssl.create_default_context()
            ca_bundle = Config.GIGACHAT_CA_BUNDLE
            if ca_bundle:
                context.load_verify_locations(cafile=ca_bundle)
        except (OSError, ssl.SSLError) as error:
            raise GenerationError(
                f"Could not load the GigaChat CA certificate from GIGACHAT_CA_BUNDLE: {error}"
            ) from error
        return context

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

    def _cursor_complete(self, spec: ModelSpec, messages: list[dict[str, str]]) -> ChatResult:
        try:
            from cursor_sdk import Agent, AgentOptions, LocalAgentOptions
        except ImportError as error:
            raise GenerationError("Install cursor-sdk to use cursor:<model>.") from error
        api_key = Config.CURSOR_API_KEY
        if not api_key:
            raise GenerationError("Set CURSOR_API_KEY in .env.")
        from django.conf import settings

        prompt = "\n\n".join(f"{item['role']}:\n{item['content']}" for item in messages)
        result = Agent.prompt(
            prompt,
            AgentOptions(
                api_key=api_key,
                model=spec.model_id,
                local=LocalAgentOptions(cwd=str(settings.BASE_DIR.parent.parent)),
            ),
        )
        text = str(getattr(result, "result", "") or "")
        if not text.strip():
            raise GenerationError("Cursor agent returned an empty message.")
        return ChatResult(text=text, model=spec.model_id, usage={})
