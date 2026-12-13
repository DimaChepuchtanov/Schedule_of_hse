from __future__ import annotations

from dataclasses import dataclass

from project_manage.settings.config import Config

from .exceptions import GenerationError

OPENROUTER_CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"
GIGACHAT_CHAT_URL = "https://api.giga.chat/v1/chat/completions"


@dataclass(frozen=True)
class ModelSpec:
    key: str
    provider: str
    model_id: str
    label: str
    free: bool
    api_url: str


def _openrouter(model_id: str, label: str) -> ModelSpec:
    return ModelSpec(
        key=f"openrouter:{model_id}",
        provider="openrouter",
        model_id=model_id,
        label=label,
        free=model_id.endswith(":free"),
        api_url=OPENROUTER_CHAT_URL,
    )


def _openai(model_id: str, label: str) -> ModelSpec:
    return ModelSpec(
        key=f"openai:{model_id}",
        provider="openai",
        model_id=model_id,
        label=label,
        free=False,
        api_url=OPENAI_CHAT_URL,
    )


def _gigachat(model_id: str, label: str) -> ModelSpec:
    return ModelSpec(
        key=f"gigachat:{model_id}",
        provider="gigachat",
        model_id=model_id,
        label=label,
        free=False,
        api_url=GIGACHAT_CHAT_URL,
    )


# Three OpenRouter :free chat models for the first bake-off.
# IDs were taken from the live OpenRouter catalog on 2026-12-06.
FREE_OPENROUTER_MODELS: tuple[ModelSpec, ...] = (
    _openrouter("google/gemma-4-31b-it:free", "Gemma 4 31B Instruct"),
    _openrouter("nvidia/nemotron-3.5-lightning:free", "Nemotron 3.5 Lightning"),
    _openrouter(
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
        "Nemotron 3 Nano Omni Reasoning",
    ),
)

OPENAI_MODELS: tuple[ModelSpec, ...] = (
    _openai("gpt-4o-mini", "GPT-4o mini"),
    _openai("gpt-4.1-mini", "GPT-4.1 mini"),
    _openai("gpt-4o", "GPT-4o"),
)

GIGACHAT_MODELS: tuple[ModelSpec, ...] = (_gigachat("GigaChat-2-Max", "GigaChat 2 Max"),)

CATALOG: dict[str, ModelSpec] = {
    spec.key: spec for spec in (*FREE_OPENROUTER_MODELS, *OPENAI_MODELS, *GIGACHAT_MODELS)
}


def default_model_key() -> str:
    return Config.GENERATION_MODEL or FREE_OPENROUTER_MODELS[0].key


def resolve_model(key: str | None = None) -> ModelSpec:
    selected = (key or default_model_key()).strip()
    if not selected:
        raise GenerationError("Set GENERATION_MODEL or pass a model key.")
    if selected in CATALOG:
        return CATALOG[selected]
    if selected.startswith("openrouter:"):
        model_id = selected.split(":", 1)[1]
        if not model_id:
            raise GenerationError("OpenRouter model id is empty.")
        return _openrouter(model_id, model_id)
    if selected.startswith("openai:"):
        model_id = selected.split(":", 1)[1]
        if not model_id:
            raise GenerationError("OpenAI model id is empty.")
        return _openai(model_id, model_id)
    if selected.startswith("gigachat:"):
        model_id = selected.split(":", 1)[1]
        if not model_id:
            raise GenerationError("GigaChat model id is empty.")
        return _gigachat(model_id, model_id)
    raise GenerationError(
        "Unknown model key. Use openrouter:<id>, openai:<id> or gigachat:<id>, "
        f"for example {FREE_OPENROUTER_MODELS[0].key}."
    )


def list_models() -> list[ModelSpec]:
    return list(CATALOG.values())
