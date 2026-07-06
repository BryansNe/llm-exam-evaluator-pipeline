"""
Origen: utils/usage_normalizer.py
Cambios:
  - 2026-04-29: además de input/output/reasoning, ahora extrae tokens de
    **prompt caching** (Anthropic `cache_read_input_tokens` /
    `cache_creation_input_tokens`, OpenAI `prompt_token_details.cached_tokens`,
    Gemini `cached_content_token_count`) para alimentar `compute_cost()` en
    `src/pricing.py`.
"""
from typing import Dict, Any


def _jsonable(obj: Any) -> Any:
    """
    Devuelve una copia JSON-serializable best-effort de `obj`.
    dicts/listas se recorren; primitivos se conservan; cualquier otra cosa se
    convierte a str(). Se usa para guardar el metadata crudo de uso sin riesgo
    de romper la serialización del record.
    """
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    if isinstance(obj, dict):
        return {str(k): _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    return str(obj)


def normalize_usage(response: Any) -> Dict[str, Any]:
    """
    Extracts and standardizes token usage from a LangChain AIMessage response.

    Priority: usage_metadata (LangChain-standardized) > response_metadata (raw provider).
    Supports OpenAI, Anthropic, and Google Gemini.

    Output keys
    -----------
    input_tokens, output_tokens, total_tokens, reasoning_tokens,
    cache_read_tokens, cache_creation_tokens, model
    """
    usage_meta = getattr(response, 'usage_metadata', None) or {}
    response_meta = getattr(response, 'response_metadata', {})

    # --- Core tokens (from LangChain's standardized usage_metadata) ---
    input_tokens = usage_meta.get('input_tokens', 0) or 0
    output_tokens = usage_meta.get('output_tokens', 0) or 0
    total_tokens = usage_meta.get('total_tokens', 0) or (input_tokens + output_tokens)

    # If usage_metadata is empty, fall back to provider-specific response_metadata
    if not input_tokens and not output_tokens:
        token_usage = response_meta.get('token_usage', {})     # OpenAI
        anthropic_usage = response_meta.get('usage', {})        # Anthropic

        input_tokens = (
            token_usage.get('prompt_tokens', 0) or
            anthropic_usage.get('input_tokens', 0) or 0
        )
        output_tokens = (
            token_usage.get('completion_tokens', 0) or
            anthropic_usage.get('output_tokens', 0) or 0
        )
        total_tokens = input_tokens + output_tokens

    # --- Reasoning/Thinking tokens ---
    reasoning_tokens = 0

    # 1. LangChain standardized path (v0.3+)
    output_details = usage_meta.get('output_token_details', {}) or {}
    reasoning_tokens = output_details.get('reasoning', 0) or 0

    # 2. Fallback: provider-specific raw metadata
    if not reasoning_tokens:
        token_usage = response_meta.get('token_usage', {})
        anthropic_usage = response_meta.get('usage', {})

        # Google Gemini specific
        # usage_metadata structure in newer langchain-google-genai often has candidates_token_details
        candidates_details = usage_meta.get('candidates_token_details', {})
        gemini_thinking = candidates_details.get('thinking', 0)

        # Also check for direct 'output_token_details' in response_metadata (raw)
        raw_output_details = response_meta.get('output_token_details', {}) or {}
        raw_reasoning = raw_output_details.get('reasoning', 0)

        reasoning_tokens = (
            token_usage.get('reasoning_tokens', 0) or          # OpenAI raw
            anthropic_usage.get('thinking_tokens', 0) or       # Anthropic raw
            usage_meta.get('thoughts_token_count', 0) or       # Google Gemini (legacy)
            gemini_thinking or                                 # Google Gemini (candidate details)
            raw_reasoning or                                   # Google Gemini (raw output details)
            0
        )

    # --- Prompt caching tokens (Anthropic / OpenAI / Gemini) ----------------
    cache_read_tokens = 0
    cache_creation_tokens = 0

    # 1. LangChain standardized path
    input_details = usage_meta.get('input_token_details', {}) or {}
    cache_read_tokens = input_details.get('cache_read', 0) or 0
    cache_creation_tokens = input_details.get('cache_creation', 0) or 0

    # 2. Fallback: provider-specific
    if not cache_read_tokens and not cache_creation_tokens:
        anthropic_usage = response_meta.get('usage', {}) or {}
        token_usage = response_meta.get('token_usage', {}) or {}

        # Anthropic
        cache_read_tokens = (
            anthropic_usage.get('cache_read_input_tokens', 0) or 0
        )
        cache_creation_tokens = (
            anthropic_usage.get('cache_creation_input_tokens', 0) or 0
        )

        # OpenAI: prompt_token_details.cached_tokens (no separa creation/read)
        if not cache_read_tokens:
            ptd = token_usage.get('prompt_tokens_details', {}) or token_usage.get('prompt_token_details', {}) or {}
            cache_read_tokens = ptd.get('cached_tokens', 0) or 0

        # Gemini: cached_content_token_count
        if not cache_read_tokens:
            cache_read_tokens = (
                usage_meta.get('cached_content_token_count', 0)
                or response_meta.get('cached_content_token_count', 0)
                or 0
            )

    # --- Model name ---
    model = (
        response_meta.get('model_name') or                     # OpenAI / Google
        response_meta.get('model') or                          # Anthropic
        'unknown'
    )

    # --- Metadata crudo de uso (para auditoría / recálculo posterior) ---
    # Guarda el usage_metadata estandarizado de LangChain (ya trae
    # input_token_details.cache_read y output_token_details.reasoning) y los
    # campos crudos del proveedor. Así el record JSON conserva el dato original
    # y nunca dependemos solo de la normalización para reconciliar el costo.
    raw_usage_metadata: Dict[str, Any] = {}
    try:
        if usage_meta:
            raw_usage_metadata["usage_metadata"] = _jsonable(usage_meta)
        rm_usage = response_meta.get('usage')          # Anthropic
        rm_token_usage = response_meta.get('token_usage')  # OpenAI
        if rm_usage:
            raw_usage_metadata["response_metadata_usage"] = _jsonable(rm_usage)
        if rm_token_usage:
            raw_usage_metadata["response_metadata_token_usage"] = _jsonable(rm_token_usage)
        extra_meta = {
            k: response_meta.get(k)
            for k in ("cached_content_token_count", "model_name", "model")
            if k in response_meta
        }
        if extra_meta:
            raw_usage_metadata["response_metadata_extra"] = _jsonable(extra_meta)
    except Exception:
        raw_usage_metadata = {}

    return {
        "input_tokens": int(input_tokens),
        "output_tokens": int(output_tokens),
        "total_tokens": int(total_tokens),
        "reasoning_tokens": int(reasoning_tokens),
        "cache_read_tokens": int(cache_read_tokens),
        "cache_creation_tokens": int(cache_creation_tokens),
        "model": model,
        "raw_usage_metadata": raw_usage_metadata,
    }
