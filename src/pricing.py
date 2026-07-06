"""
src/pricing.py
==============
Tabla de precios por modelo y helpers para calcular costo USD de una llamada
LLM, contemplando:

  - Tokens de input regulares
  - Tokens de output regulares
  - Tokens de **reasoning / thinking** (Claude extended-thinking, OpenAI o-*,
    Gemini 2.5 thinking) — se cobran como output en todos los providers.
  - **Prompt caching** (Anthropic / OpenAI / Gemini):
      * cache_read_tokens     → leídos desde cache (≈ 10% del input rate).
      * cache_creation_tokens → escritos a cache (≈ 125% del input rate
        en Anthropic 5-min TTL; OpenAI/Gemini varían).
  - **Tokens de imágenes**: en todos los providers actuales (Claude, GPT-4o,
    Gemini) los tokens de imagen están **ya contabilizados dentro de
    `input_tokens`**, así que esta función NO los suma aparte. Se reporta
    `images_tokens` solo a fines informativos si se conoce.

Si el `model_id` no está registrado en `MODEL_PRICING`, en vez de devolver 0.0
silenciosamente se emite un `warnings.warn(...)` y se devuelve `None` para
costo total — así nunca aparece un costo "0.00 USD" engañoso en el log.

⚠️  IMPORTANTE: las tarifas cambian sin aviso. Verificar manualmente cada 1-2
meses contra:
  - Anthropic:  https://www.anthropic.com/pricing
  - OpenAI:     https://platform.openai.com/docs/pricing
  - Google:     https://ai.google.dev/gemini-api/docs/pricing
Y actualizar `PRICING_VERIFIED_AT`.
"""
from __future__ import annotations

import re
import warnings
from dataclasses import dataclass, asdict
from datetime import date
from typing import Dict, Optional


# Fecha en que se revisaron por última vez las tarifas oficiales.
# Actualizar al cambiar la tabla `MODEL_PRICING`.
# 2026-06-21: re-verificados vs web los 5 modelos en uso (gemini-3-flash,
# gemini-3.5-flash, gemini-3.1-pro-preview, gpt-5.4-mini, claude-haiku-4-5);
# todas las tarifas SIN CAMBIOS respecto a 2026-05-20.
PRICING_VERIFIED_AT: str = "2026-06-21"


# =============================================================================
# Estructura de pricing por modelo
# =============================================================================
@dataclass(frozen=True)
class ModelPricing:
    """
    Tarifas USD por **millón de tokens** (USD/Mtok) para un modelo dado.

    Si `cache_read_per_mtok` es None, se asume 10% del input (regla Anthropic).
    Si `cache_write_per_mtok` es None, se asume 125% del input (Anthropic 5min TTL);
    los providers que no cobran cache write lo dejan en 0 explícitamente.

    **Tarifa escalonada (>200K tokens)**: algunos modelos de Google (Gemini Pro)
    cobran más caro cuando el prompt supera `tier_threshold_tokens`. Si
    `tier_threshold_tokens` es None no hay escalón. Cuando el `input_tokens` de la
    llamada supera el umbral, se factura TODO el prompt y la salida a las tarifas
    `*_per_mtok_high`. Para prompts pequeños (ej. Certamen 2, ~5-15K) nunca aplica.
    """
    input_per_mtok:        float
    output_per_mtok:       float
    cache_read_per_mtok:   Optional[float] = None
    cache_write_per_mtok:  Optional[float] = None
    notes:                 str = ""

    # --- Tarifa escalonada opcional para prompts > tier_threshold_tokens ---
    tier_threshold_tokens:    Optional[int]   = None
    input_per_mtok_high:      Optional[float] = None
    output_per_mtok_high:     Optional[float] = None
    cache_read_per_mtok_high: Optional[float] = None

    @property
    def effective_cache_read(self) -> float:
        return self.cache_read_per_mtok if self.cache_read_per_mtok is not None \
            else round(self.input_per_mtok * 0.10, 4)

    @property
    def effective_cache_write(self) -> float:
        return self.cache_write_per_mtok if self.cache_write_per_mtok is not None \
            else round(self.input_per_mtok * 1.25, 4)

    def rates_for(self, input_tokens: int) -> tuple[float, float, float]:
        """
        Devuelve (input_rate, output_rate, cache_read_rate) USD/Mtok según si el
        prompt supera el umbral escalonado. Si no hay escalón configurado o el
        prompt no lo supera, devuelve las tarifas base.
        """
        if (
            self.tier_threshold_tokens is not None
            and int(input_tokens) > int(self.tier_threshold_tokens)
        ):
            in_rate = self.input_per_mtok_high if self.input_per_mtok_high is not None else self.input_per_mtok
            out_rate = self.output_per_mtok_high if self.output_per_mtok_high is not None else self.output_per_mtok
            if self.cache_read_per_mtok_high is not None:
                cr_rate = self.cache_read_per_mtok_high
            else:
                cr_rate = round(in_rate * 0.10, 4)
            return in_rate, out_rate, cr_rate
        return self.input_per_mtok, self.output_per_mtok, self.effective_cache_read


# =============================================================================
# Tabla maestra (USD por millón de tokens). Ver PRICING_VERIFIED_AT.
# =============================================================================
MODEL_PRICING: Dict[str, ModelPricing] = {
    # ----- Anthropic — VERIFICADO 2026-05-11 vs platform.claude.com (sin cambios respecto a 2026-04-29) ----------
    # Opus 4.5+ usa el nuevo pricing reducido ($5/$25). Opus 4/4.1 mantienen
    # el histórico ($15/$75). Cache write 5min = 1.25× input; cache read = 0.10× input.
    "claude-opus-4-7":           ModelPricing( 5.00, 25.00, 0.50,  6.25, "Opus 4.7 (nuevo pricing)"),
    "claude-opus-4-6":           ModelPricing( 5.00, 25.00, 0.50,  6.25, "Opus 4.6"),
    "claude-opus-4-5":           ModelPricing( 5.00, 25.00, 0.50,  6.25, "Opus 4.5"),
    "claude-opus-4-1":           ModelPricing(15.00, 75.00, 1.50, 18.75, "Opus 4.1 (pricing histórico)"),
    "claude-opus-4":             ModelPricing(15.00, 75.00, 1.50, 18.75, "Opus 4 (pricing histórico)"),
    "claude-sonnet-4-6":         ModelPricing( 3.00, 15.00, 0.30,  3.75, "Sonnet 4.6"),
    "claude-sonnet-4-5":         ModelPricing( 3.00, 15.00, 0.30,  3.75, "Sonnet 4.5"),
    "claude-sonnet-4":           ModelPricing( 3.00, 15.00, 0.30,  3.75, "Sonnet 4"),
    "claude-haiku-4-5-20251001": ModelPricing( 1.00,  5.00, 0.10,  1.25, "Haiku 4.5"),
    "claude-haiku-3-5":          ModelPricing( 0.80,  4.00, 0.08,  1.00, "Haiku 3.5"),

    # ----- OpenAI — VERIFICADO 2026-05-17 vs developers.openai.com/api/docs/pricing -----
    # Cross-check: informe técnico "Modelos OpenAI: Comparativa Detallada (Mayo 2026)"
    # + cloudzero.com/blog/openai-pricing (apr 30 2026).
    # cache_read = tarifa explícita del proveedor; cache_write = 0 (OpenAI NO cobra
    # creación de caché). Para variantes -pro la doc oficial marca "N/A" en cached
    # input → se asume sin descuento (cache_read = input rate).
    #
    # --- Frontera Omnimodal (GPT-5.5, lanzada abr 2026, contexto 1.05M) ---
    # Recargo: prompts >272k tokens se facturan a 2× input y 1.5× output.
    "gpt-5.5":                   ModelPricing( 5.00, 30.00,   0.50,  0.00, "GPT-5.5 omnimodal nativo; ctx 1.05M"),
    "gpt-5.5-pro":               ModelPricing(30.00, 180.00, 30.00,  0.00, "GPT-5.5 Pro (mitigación errores absolutos; sin caché discount)"),

    # --- Producción y Eficiencia (GPT-5.4, lanzada mar 2026) ---
    "gpt-5.4":                   ModelPricing( 2.50, 15.00,   0.25,  0.00, "GPT-5.4 texto+visión; ctx 1.05M; MMMU-Pro 81.2%"),
    "gpt-5.4-pro":               ModelPricing(30.00, 180.00, 30.00,  0.00, "GPT-5.4 Pro (variante analítica; sin caché discount)"),
    "gpt-5.4-mini":              ModelPricing( 0.75,  4.50,   0.075, 0.00, "GPT-5.4 mini texto+visión; ctx 400k; MMMU-Pro 76.6%"),
    "gpt-5.4-nano":              ModelPricing( 0.20,  1.25,   0.02,  0.00, "GPT-5.4 nano clasificación/triaje; ctx 400k (sustituye a gpt-4.1-nano)"),

    # --- Razonamiento Profundo (serie o; RL durante inferencia, ctx 200k) ---
    "o3":                        ModelPricing( 2.00,  8.00,   0.50,  0.00, "o3 reasoning STEM"),
    "o3-pro":                    ModelPricing(20.00, 80.00,  20.00,  0.00, "o3-pro deep research (Responses API + background mode; sin caché discount)"),
    "o4-mini":                   ModelPricing( 1.10,  4.40,   0.28,  0.00, "o4-mini lógica eficiente; ~66% más barato que gpt-5.4"),

    # --- Especializado / Codex ---
    "gpt-5.3-codex":             ModelPricing( 1.75, 14.00,   0.175, 0.00, "GPT-5.3 Codex ingeniería de software; ctx 128k"),

    # --- Deep Research (sólo Batch API) ---
    "o3-deep-research":          ModelPricing( 5.00, 20.00,   0.50,  0.00, "o3 Deep Research (batch only)"),
    "o4-mini-deep-research":     ModelPricing( 1.00,  4.00,   0.10,  0.00, "o4-mini Deep Research (batch only)"),

    # ----- OpenAI - LEGACY (deprecados antes/durante 2026; conservados sólo para
    #       retro-cálculo de costos de logs históricos). NO usar en runs nuevas.
    "gpt-4o":                    ModelPricing( 2.50, 10.00,   1.25,  0.00, "[DEPRECADO 2026-02-13] GPT-4o; sustituido por gpt-5.4"),
    "gpt-4o-mini":               ModelPricing( 0.15,  0.60,   0.075, 0.00, "[DEPRECADO 2026-02-13] GPT-4o mini; sustituido por gpt-5.4-mini"),
    "gpt-4o-audio-preview":      ModelPricing( 2.50, 10.00,   1.25,  0.00, "[DEPRECADO 2026-07-23] gpt-4o-audio-preview; sustituido por gpt-realtime-2"),
    "gpt-4.1":                   ModelPricing( 2.00,  8.00,   0.50,  0.00, "[DEPRECADO 2026-02-13] GPT-4.1; sustituido por gpt-5.4"),
    "gpt-4.1-mini":              ModelPricing( 0.40,  1.60,   0.10,  0.00, "[DEPRECADO 2026-02-13] GPT-4.1 mini; sustituido por gpt-5.4-mini"),
    "gpt-4.1-nano":              ModelPricing( 0.10,  0.40,   0.025, 0.00, "[DEPRECADO 2026-02-13] GPT-4.1 nano; sustituido por gpt-5.4-nano"),
    "o1":                        ModelPricing(15.00, 60.00,   7.50,  0.00, "[DEPRECADO] o1; sustituido por o3"),
    "o1-mini":                   ModelPricing( 1.10,  4.40,   0.55,  0.00, "[DEPRECADO] o1-mini; sustituido por o4-mini"),
    "o1-pro":                    ModelPricing(150.00, 600.00, 0.00,  0.00, "[DEPRECADO] o1-pro; sustituido por o3-pro"),
    "o3-mini":                   ModelPricing( 1.10,  4.40,   0.55,  0.00, "[DEPRECADO] o3-mini; sustituido por o4-mini"),
    "gpt-5":                     ModelPricing( 1.25, 10.00,   0.125, 0.00, "[DEPRECADO 2026-02-13] GPT-5 (Instant/Thinking); sustituido por gpt-5.5"),
    "gpt-5-mini":                ModelPricing( 0.25,  2.00,   0.025, 0.00, "[DEPRECADO] GPT-5 mini; sustituido por gpt-5.4-mini"),
    "gpt-5-nano":                ModelPricing( 0.05,  0.40,   0.005, 0.00, "[DEPRECADO] GPT-5 nano; sustituido por gpt-5.4-nano"),

    # ----- Google Gemini — VERIFICADO 2026-05-11 vs ai.google.dev -----------
    # Cache read rates corregidos (eran inflados ~2.5x respecto al rate oficial).
    # gemini-3-flash y gemini-3-pro (sin -preview) no están listados en la doc
    # al 2026-05-11; se asume el mismo rate que la variante -preview correspondiente.
    # gemini-3.5-flash añadido el 2026-05-20 (lanzado en Google I/O 2026, GA
    # 2026-05-19) verificado vs ai.google.dev: 3× el rate de gemini-3-flash.
    "gemini-2.5-pro":            ModelPricing( 1.25, 10.00, 0.125, 0.00, "Gemini 2.5 Pro (≤200K; >200K: 2.50/15.00, cache 0.25)",
                                               tier_threshold_tokens=200_000, input_per_mtok_high=2.50, output_per_mtok_high=15.00, cache_read_per_mtok_high=0.25),
    "gemini-2.5-flash":          ModelPricing( 0.30,  2.50, 0.03,  0.00, "Gemini 2.5 Flash"),
    "gemini-2.5-flash-lite":     ModelPricing( 0.10,  0.40, 0.01,  0.00, "Gemini 2.5 Flash-Lite"),
    "gemini-3-flash":            ModelPricing( 0.50,  3.00, 0.05,  0.00, "Gemini 3 Flash (mismo rate que -preview; no listado oficialmente al 2026-05-11)"),
    "gemini-3-flash-preview":    ModelPricing( 0.50,  3.00, 0.05,  0.00, "Gemini 3 Flash Preview"),
    "gemini-3.1-flash-lite":     ModelPricing( 0.25,  1.50, 0.025, 0.00, "Gemini 3.1 Flash-Lite"),
    "gemini-3.5-flash":          ModelPricing( 1.50,  9.00, 0.15,  0.00, "Gemini 3.5 Flash (GA 2026-05-19, I/O 2026; output incluye thinking tokens; sin split ≤200K/>200K). Non-global: 1.65/9.90"),
    "gemini-3-pro":              ModelPricing( 2.00, 12.00, 0.20,  0.00, "Gemini 3 Pro (≤200K; alias preview; no listado oficialmente al 2026-05-11)",
                                               tier_threshold_tokens=200_000, input_per_mtok_high=4.00, output_per_mtok_high=18.00, cache_read_per_mtok_high=0.40),
    "gemini-3.1-pro-preview":    ModelPricing( 2.00, 12.00, 0.20,  0.00, "Gemini 3.1 Pro Preview (≤200K; >200K: 4.00/18.00, cache 0.40)",
                                               tier_threshold_tokens=200_000, input_per_mtok_high=4.00, output_per_mtok_high=18.00, cache_read_per_mtok_high=0.40),

    # ----- Mocks: sin costo --------------------------------------------------
    "mock-transcribe":           ModelPricing(0.0, 0.0, 0.0, 0.0, "Mock; no API call"),
    "mock-analyze":              ModelPricing(0.0, 0.0, 0.0, 0.0, "Mock; no API call"),
    "mock-gpt-4-vision":         ModelPricing(0.0, 0.0, 0.0, 0.0, "Mock; no API call"),
}


# =============================================================================
# Alias y normalización de model_id
# =============================================================================
# Los proveedores a veces devuelven el nombre del modelo con un sufijo de fecha
# (OpenAI: "gpt-5.4-mini-2026-03-17") o un prefijo "models/" (Google). Estos
# alias mapean esas variantes a la clave canónica de MODEL_PRICING. La
# normalización automática (quitar "models/" y sufijos de fecha) cubre la
# mayoría; este dict es para casos que no se resuelven por reglas.
MODEL_ALIASES: Dict[str, str] = {
    # Anthropic: el nombre corto sin snapshot → snapshot tarifado
    "claude-haiku-4-5": "claude-haiku-4-5-20251001",
}

# Sufijos de fecha que algunos proveedores anexan al nombre del modelo.
_DATE_SUFFIX_RE = re.compile(r"-(?:\d{4}-\d{2}-\d{2}|\d{8})$")


def _normalize_model_id(model_id: str) -> str:
    """
    Normaliza el `model_id` devuelto por el proveedor para hacer match contra
    MODEL_PRICING. NO consulta la tabla; solo limpia el string:
      - strip() de espacios
      - quita prefijo "models/" (Google)
    Devuelve el id limpio (sin resolver alias ni quitar fecha todavía).
    """
    mid = (model_id or "").strip()
    if mid.startswith("models/"):
        mid = mid[len("models/"):]
    return mid


# =============================================================================
# API de cálculo de costo
# =============================================================================
def get_pricing(model_id: str) -> Optional[ModelPricing]:
    """
    Devuelve ModelPricing o None si el modelo no está registrado.

    Resuelve el id de forma robusta en este orden:
      1. match exacto;
      2. limpieza (strip + quitar prefijo "models/");
      3. alias conocido (MODEL_ALIASES);
      4. quitar sufijo de fecha (-YYYY-MM-DD o -YYYYMMDD) y reintentar exacto/alias.
    Así un "gpt-5.4-mini-2026-03-17" o "models/gemini-3.1-pro-preview" hacen match.
    """
    if model_id in MODEL_PRICING:
        return MODEL_PRICING[model_id]

    mid = _normalize_model_id(model_id)
    if mid in MODEL_PRICING:
        return MODEL_PRICING[mid]
    if mid in MODEL_ALIASES and MODEL_ALIASES[mid] in MODEL_PRICING:
        return MODEL_PRICING[MODEL_ALIASES[mid]]

    stripped = _DATE_SUFFIX_RE.sub("", mid)
    if stripped != mid:
        if stripped in MODEL_PRICING:
            return MODEL_PRICING[stripped]
        if stripped in MODEL_ALIASES and MODEL_ALIASES[stripped] in MODEL_PRICING:
            return MODEL_PRICING[MODEL_ALIASES[stripped]]

    return None


def compute_cost(
    model_id: str,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    reasoning_tokens: int = 0,
    cache_read_tokens: int = 0,
    cache_creation_tokens: int = 0,
    image_tokens: int = 0,
) -> Dict[str, Optional[float]]:
    """
    Calcula el costo USD desglosado para una llamada LLM.

    Reglas:
      - `input_tokens` ya incluye los tokens de imagen y los tokens cacheados
        (así lo reportan Anthropic, OpenAI y Google). Para no cobrar dos veces
        descontamos los `cache_read_tokens` y `cache_creation_tokens` del
        bucket "input regular".
      - **`reasoning_tokens` es un SUBCONJUNTO de `output_tokens`, no un bucket
        aparte.** Los wrappers de LangChain reportan el output incluyendo el
        thinking: Gemini (`output_tokens = candidates + thoughts`, ver
        `langchain_google_genai/chat_models.py`), OpenAI (`completion_tokens`
        incluye `reasoning_tokens`) y Anthropic (thinking cuenta como output).
        Por eso `cost_output_usd` ya cubre el thinking y `cost_reasoning_usd`
        se reporta solo de forma INFORMATIVA (qué porción del costo de output
        fue thinking) y **NO se suma al total** (sumarlo era doble conteo).
      - Tarifa escalonada: si el modelo define un escalón (>200K) y
        `input_tokens` lo supera, se usan las tarifas altas (`rates_for`).
      - `image_tokens` se devuelve como métrica informativa pero NO se suma
        aparte porque ya está dentro de `input_tokens`.

    Returns
    -------
    dict con keys:
      cost_input_usd        — input regular (descontado el cache)
      cost_output_usd       — output completo (incluye el thinking)
      cost_reasoning_usd    — INFORMATIVO: porción del output que fue thinking
                              (⊆ cost_output_usd; NO se suma al total)
      cost_cache_read_usd
      cost_cache_write_usd
      cost_total_usd        — ci + co + cache_read + cache_write; None si modelo desconocido
      pricing_known         — True si el modelo estaba en la tabla
      verified_at           — fecha de la última verificación de tarifas
    """
    pricing = get_pricing(model_id)
    if pricing is None:
        warnings.warn(
            f"[pricing] model_id={model_id!r} no está en MODEL_PRICING — "
            f"costo se reporta como None. Agregar tarifas en src/pricing.py.",
            stacklevel=2,
        )
        return {
            "cost_input_usd":       None,
            "cost_output_usd":      None,
            "cost_reasoning_usd":   None,
            "cost_cache_read_usd":  None,
            "cost_cache_write_usd": None,
            "cost_total_usd":       None,
            "pricing_known":        False,
            "verified_at":          PRICING_VERIFIED_AT,
        }

    # Cuántos tokens "regulares" (no-cache) hay en input
    cached = max(0, int(cache_read_tokens) + int(cache_creation_tokens))
    regular_input = max(0, int(input_tokens) - cached)

    # Tarifas según escalón (>200K). Para prompts chicos devuelve las base.
    input_rate, output_rate, cache_read_rate = pricing.rates_for(int(input_tokens))

    def _per_mtok(n: int, rate: float) -> float:
        return round(rate * (n / 1_000_000.0), 6)

    ci  = _per_mtok(regular_input,                input_rate)
    co  = _per_mtok(int(output_tokens),           output_rate)
    # cr es INFORMATIVO (⊆ co): cuánto del output fue thinking. NO entra al total.
    cr  = _per_mtok(int(reasoning_tokens),        output_rate)
    crd = _per_mtok(int(cache_read_tokens),       cache_read_rate)
    cwr = _per_mtok(int(cache_creation_tokens),   pricing.effective_cache_write)

    return {
        "cost_input_usd":       ci,
        "cost_output_usd":      co,
        "cost_reasoning_usd":   cr,
        "cost_cache_read_usd":  crd,
        "cost_cache_write_usd": cwr,
        "cost_total_usd":       round(ci + co + crd + cwr, 6),
        "pricing_known":        True,
        "verified_at":          PRICING_VERIFIED_AT,
    }


# =============================================================================
# Compatibilidad hacia atrás con la API antigua de experiment_log.py
# (estimate_cost_usd devolvía una tupla simple).
# =============================================================================
def estimate_cost_usd_simple(
    model_id: str,
    in_tokens: int,
    out_tokens: int,
) -> tuple[Optional[float], Optional[float], Optional[float]]:
    """
    Versión simplificada — solo input/output, sin cache ni reasoning.
    Mantiene el formato (cost_in, cost_out, cost_total) por retrocompatibilidad.
    Devuelve (None, None, None) si el modelo no está en la tabla.
    """
    breakdown = compute_cost(model_id, input_tokens=in_tokens, output_tokens=out_tokens)
    return (
        breakdown["cost_input_usd"],
        breakdown["cost_output_usd"],
        breakdown["cost_total_usd"],
    )


__all__ = [
    "ModelPricing",
    "MODEL_PRICING",
    "PRICING_VERIFIED_AT",
    "get_pricing",
    "compute_cost",
    "estimate_cost_usd_simple",
]
