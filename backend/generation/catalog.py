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


def _cursor(model_id: str, label: str) -> ModelSpec:
    return ModelSpec(
        key=f"cursor:{model_id}",
        provider="cursor",
        model_id=model_id,
        label=label,
        free=False,
        api_url="",
    )


def _solver() -> ModelSpec:
    return ModelSpec(
        key="solver:ortools",
        provider="solver",
        model_id="ortools",
        label="Только OR-Tools (без LLM)",
        free=True,
        api_url="",
    )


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

GIGACHAT_MODELS: tuple[ModelSpec, ...] = (
    _gigachat("GigaChat-3-Ultra", "GigaChat 3 Ultra"),
    _gigachat("GigaChat-2-Max", "GigaChat 2 Max"),
    _gigachat("GigaChat-2-Pro", "GigaChat 2 Pro"),
    _gigachat("GigaChat-2-Lite", "GigaChat 2 Lite"),
)

CURSOR_MODELS: tuple[ModelSpec, ...] = (_cursor("composer-2.5", "Cursor Composer 2.5"),)

CATALOG: dict[str, ModelSpec] = {
    spec.key: spec
    for spec in (
        _solver(),
        *GIGACHAT_MODELS,
        *CURSOR_MODELS,
        *OPENAI_MODELS,
        *FREE_OPENROUTER_MODELS,
    )
}


def default_model_key() -> str:
    return Config.GENERATION_MODEL or "gigachat:GigaChat-2-Max"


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
    if selected.startswith("cursor:"):
        model_id = selected.split(":", 1)[1]
        if not model_id:
            raise GenerationError("Cursor model id is empty.")
        return _cursor(model_id, model_id)
    if selected in {"solver:ortools", "ortools"}:
        return _solver()
    raise GenerationError(
        "Unknown model key. Use solver:ortools, gigachat:<id>, cursor:<id>, "
        "openai:<id> or openrouter:<id>."
    )


def model_is_available(spec: ModelSpec) -> bool:
    if spec.provider == "solver":
        return True
    if spec.provider == "gigachat":
        return bool(Config.GIGACHAT_API_KEY)
    if spec.provider == "openai":
        return bool(Config.OPENAI_API_KEY)
    if spec.provider == "openrouter":
        return bool(Config.OPENROUTER_API_KEY)
    if spec.provider == "cursor":
        if not Config.CURSOR_API_KEY:
            return False
        try:
            import cursor_sdk  # noqa: F401
        except ImportError:
            return False
        return True
    return False


def list_models() -> list[ModelSpec]:
    return list(CATALOG.values())


def list_models_for_ui() -> list[dict[str, object]]:
    return [
        {
            "key": spec.key,
            "label": spec.label,
            "provider": spec.provider,
            "available": model_is_available(spec),
        }
        for spec in list_models()
    ]
