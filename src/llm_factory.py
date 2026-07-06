"""
Origen: utils/llm_factory.py
Cambios:
  - ya no recibe un `user` Django con .get_api_key(). En su lugar acepta
    `api_key` directo o lo resuelve desde variables de entorno
    (GOOGLE_GENAI_API_KEY / OPENAI_API_KEY / ANTHROPIC_API_KEY).
  - LLMModel se importa desde src/models.py (Pydantic, no Django).
  - se agregan helpers para cargar modelos desde configs/models.yaml.

Lógica intacta.
"""
import logging
import os
from typing import Optional

from langchain_core.language_models.chat_models import BaseChatModel

from .models import LLMModel, Provider

logger = logging.getLogger(__name__)


# Mapping de provider → variable de entorno con la API key.
ENV_KEY_BY_PROVIDER = {
    Provider.GOOGLE: "GOOGLE_GENAI_API_KEY",
    Provider.OPENAI: "OPENAI_API_KEY",
    Provider.ANTHROPIC: "ANTHROPIC_API_KEY",
}


def _resolve_api_key(provider: Provider, explicit_key: Optional[str] = None) -> str:
    if explicit_key:
        return explicit_key
    env_var = ENV_KEY_BY_PROVIDER[provider]
    api_key = os.environ.get(env_var)
    if not api_key:
        raise ValueError(
            f"{provider.value.title()} API Key not found. "
            f"Set the environment variable {env_var} or pass api_key=... to create_llm()."
        )
    return api_key


def create_llm(
    llm_model: LLMModel,
    temperature: float,
    max_tokens: int,
    enable_thinking: bool = False,
    reasoning_effort: str | None = None,
    api_key: Optional[str] = None,
) -> BaseChatModel:
    """
    Factory for LangChain chat model instances.

    When `enable_thinking=True` AND the model supports it (`is_thinking_model`),
    we rely on the provider's default thinking budget (i.e., we do NOT pass the
    thinking parameter so the model uses its built-in defaults).

    When thinking is NOT enabled (or the model doesn't support it), we explicitly
    disable it to ensure deterministic behavior.

    Args:
        llm_model: LLMModel record (Pydantic) con provider, model_id, is_thinking_model.
        temperature: Sampling temperature.
        max_tokens: Maximum output tokens.
        enable_thinking: Whether the user toggled thinking on.
        reasoning_effort: Optional effort level (e.g. 'low', 'medium', 'high').
                          Only applied when thinking is enabled.
        api_key: Override explícito de la API key (si no se pasa se lee del entorno).

    Returns:
        A configured BaseChatModel instance.

    Raises:
        ValueError: If the API key is missing.
        NotImplementedError: If the provider is unsupported.
    """
    provider = llm_model.provider if isinstance(llm_model.provider, Provider) else Provider(llm_model.provider)
    should_think = enable_thinking and llm_model.is_thinking_model
    # Only pass effort when thinking is active
    effort = reasoning_effort if should_think else None

    logger.info(
        f"Creating LLM: {provider.value} - {llm_model.model_id} "
        f"(Thinking: {should_think}, Effort: {effort})"
    )

    resolved_key = _resolve_api_key(provider, api_key)

    if provider == Provider.GOOGLE:
        return _create_google(resolved_key, llm_model, temperature, max_tokens, should_think, effort)

    if provider == Provider.OPENAI:
        return _create_openai(resolved_key, llm_model, temperature, max_tokens, should_think, effort)

    if provider == Provider.ANTHROPIC:
        return _create_anthropic(resolved_key, llm_model, temperature, max_tokens, should_think, effort)

    raise NotImplementedError(f"Provider '{provider}' is not supported yet.")


# ---------------------------------------------------------------------------
# Provider-specific builders
# ---------------------------------------------------------------------------

def _create_google(
    api_key: str, llm_model: LLMModel, temperature: float, max_tokens: int,
    should_think: bool, reasoning_effort: str | None = None,
) -> BaseChatModel:
    from langchain_google_genai import ChatGoogleGenerativeAI

    kwargs: dict = {
        "model": llm_model.model_id,
        "temperature": temperature,
        "max_output_tokens": max_tokens,
        "google_api_key": api_key,
        "timeout": 240,  # 4 min: colchon para llamadas largas con thinking ON.
    }

    if should_think:
        # If a specific effort level was chosen, pass it as thinking_level.
        # Otherwise let the model use its built-in default.
        if reasoning_effort:
            kwargs["thinking_level"] = reasoning_effort
    elif llm_model.is_thinking_model:
        # Model supports thinking but user chose to disable it.
        kwargs["thinking_budget"] = 0

    return ChatGoogleGenerativeAI(**kwargs)


def _create_openai(
    api_key: str, llm_model: LLMModel, temperature: float, max_tokens: int,
    should_think: bool, reasoning_effort: str | None = None,
) -> BaseChatModel:
    from langchain_openai import ChatOpenAI

    kwargs: dict = {
        "model": llm_model.model_id,  # pyright: ignore[reportCallIssue]
        "temperature": temperature,
        "max_tokens": max_tokens,  # pyright: ignore[reportCallIssue]
        "api_key": api_key,
        "timeout": 240,  # 4 min: colchon para llamadas largas con thinking ON.
    }

    if should_think:
        # If a specific effort level was chosen, pass it via the reasoning param.
        # Otherwise let the model use its built-in default.
        if reasoning_effort:
            kwargs["reasoning"] = {"effort": reasoning_effort, "summary": "auto"}
    # Thinking OFF en un modelo de razonamiento OpenAI (GPT-5.x): NO se pasa ningún
    # parámetro de reasoning -> vía Chat Completions estándar -> 0 reasoning tokens.
    # Forzar `reasoning_effort="low"` NO es un "off" real (produce ~1.6k reasoning
    # tokens). Verificar reasoning_tokens==0 en el primer record si se desactiva.

    return ChatOpenAI(**kwargs)


def _create_anthropic(
    api_key: str, llm_model: LLMModel, temperature: float, max_tokens: int,
    should_think: bool, reasoning_effort: str | None = None,
) -> BaseChatModel:
    from langchain_anthropic import ChatAnthropic

    kwargs: dict = {
        "model_name": llm_model.model_id,  # pyright: ignore[reportCallIssue]
        "temperature": temperature,  # pyright: ignore[reportCallIssue]
        "max_tokens": max_tokens,  # pyright: ignore[reportCallIssue]
        "api_key": api_key,
        "timeout": 300,  # 5 min: Anthropic con thinking puede tardar más que el default de 120s.
    }

    if should_think:
        # Anthropic requires temperature=1 when extended thinking is active.
        kwargs["temperature"] = 1
        # IMPORTANTE: budget_tokens DEBE ser estrictamente menor que max_tokens
        # (la doc de Anthropic dice "max_tokens incluye thinking + response").
        # Antes asignábamos budget=max_tokens → 0 tokens para output visible.
        # Ahora usamos 50% de max_tokens (al menos 1024) como budget, dejando
        # el resto para la respuesta. Si el usuario quiere otra proporción,
        # debe pasar un max_tokens más alto.
        budget = max(1024, max_tokens // 2)
        if budget >= max_tokens:
            budget = max(1024, max_tokens - 1024)
        kwargs["thinking"] = {"type": "enabled", "budget_tokens": budget}
        # If a specific effort level was chosen, pass it.
        if reasoning_effort:
            kwargs["effort"] = reasoning_effort
    elif llm_model.is_thinking_model:
        # Model supports thinking but user chose to disable it.
        kwargs["thinking"] = {"type": "disabled"}

    return ChatAnthropic(**kwargs)  # pyright: ignore[reportCallIssue]
