"""
tests/test_pricing.py
======================
Tests del modelo de costo (src/pricing.py). Cubren los casos que el refactor
de 2026-05-30 puede romper:

  - reasoning ⊆ output (no doble conteo en el total).
  - normalización de model_id (sufijo de fecha, prefijo "models/", alias).
  - descuento de prompt-cache (input regular = input − cache).
  - modelo desconocido → None + warning.
  - tarifa escalonada >200K.
"""
import warnings

import pytest

from src.pricing import (
    compute_cost,
    get_pricing,
    MODEL_PRICING,
)


# ---------------------------------------------------------------------------
# reasoning ⊆ output (anti doble conteo)
# ---------------------------------------------------------------------------
def test_reasoning_no_se_suma_al_total():
    """El total NO debe incluir cost_reasoning aparte (output ya lo contiene)."""
    # gemini-3.1-pro-preview: input 1.25? -> usar valores conocidos de la tabla
    p = MODEL_PRICING["gemini-3.1-pro-preview"]
    ti, to, tr = 1000, 6727, 4874  # to ya incluye tr
    bd = compute_cost(
        "gemini-3.1-pro-preview",
        input_tokens=ti, output_tokens=to, reasoning_tokens=tr,
    )
    expected_total = round(
        ti / 1e6 * p.input_per_mtok + to / 1e6 * p.output_per_mtok, 6
    )
    assert bd["cost_total_usd"] == expected_total
    # cost_reasoning es informativo y ⊆ cost_output
    assert bd["cost_reasoning_usd"] <= bd["cost_output_usd"]
    assert bd["cost_reasoning_usd"] == round(tr / 1e6 * p.output_per_mtok, 6)


def test_reasoning_cero_no_cambia_total():
    a = compute_cost("claude-haiku-4-5-20251001", input_tokens=100, output_tokens=200, reasoning_tokens=0)
    b = compute_cost("claude-haiku-4-5-20251001", input_tokens=100, output_tokens=200)
    assert a["cost_total_usd"] == b["cost_total_usd"]


def test_record_real_gemini31pro():
    """Reproduce el record real C/0002: total esperado ~0.0937 (antes 0.1522)."""
    bd = compute_cost(
        "gemini-3.1-pro-preview",
        input_tokens=14000, output_tokens=6727, reasoning_tokens=4874,
        cache_read_tokens=8335,
    )
    assert bd["cost_total_usd"] == pytest.approx(0.093721, abs=1e-6)


# ---------------------------------------------------------------------------
# Normalización de model_id
# ---------------------------------------------------------------------------
def test_openai_snapshot_con_fecha_resuelve():
    """'gpt-5.4-mini-2026-03-17' debe matchear 'gpt-5.4-mini' (no costo null)."""
    bd = compute_cost("gpt-5.4-mini-2026-03-17", input_tokens=1000, output_tokens=500)
    assert bd["pricing_known"] is True
    assert bd["cost_total_usd"] is not None and bd["cost_total_usd"] > 0


def test_models_prefix_resuelve():
    assert get_pricing("models/gemini-3.1-pro-preview") is not None


def test_alias_haiku_sin_snapshot():
    assert get_pricing("claude-haiku-4-5") is MODEL_PRICING["claude-haiku-4-5-20251001"]


def test_match_exacto_tiene_prioridad():
    assert get_pricing("gemini-3.5-flash") is MODEL_PRICING["gemini-3.5-flash"]


def test_anthropic_snapshot_yyyymmdd():
    """Sufijo -YYYYMMDD también se normaliza vía alias del nombre corto."""
    # 'claude-sonnet-4-6-20260101' -> quita fecha -> 'claude-sonnet-4-6' (clave real)
    assert get_pricing("claude-sonnet-4-6-20260101") is MODEL_PRICING["claude-sonnet-4-6"]


# ---------------------------------------------------------------------------
# Cache
# ---------------------------------------------------------------------------
def test_cache_read_descuenta_input_regular():
    p = MODEL_PRICING["gemini-3.1-pro-preview"]
    ti, tcr = 10000, 8000
    bd = compute_cost("gemini-3.1-pro-preview", input_tokens=ti, output_tokens=0, cache_read_tokens=tcr)
    regular = ti - tcr
    assert bd["cost_input_usd"] == round(regular / 1e6 * p.input_per_mtok, 6)
    assert bd["cost_cache_read_usd"] == round(tcr / 1e6 * p.effective_cache_read, 6)


# ---------------------------------------------------------------------------
# Modelo desconocido
# ---------------------------------------------------------------------------
def test_modelo_desconocido_devuelve_none_y_warning():
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        bd = compute_cost("modelo-que-no-existe-xyz", input_tokens=100, output_tokens=10)
    assert bd["cost_total_usd"] is None
    assert bd["pricing_known"] is False
    assert any("MODEL_PRICING" in str(x.message) for x in w)


# ---------------------------------------------------------------------------
# Tarifa escalonada >200K
# ---------------------------------------------------------------------------
def test_tier_alto_aplica_sobre_umbral():
    low = compute_cost("gemini-2.5-pro", input_tokens=100_000, output_tokens=1000)
    high = compute_cost("gemini-2.5-pro", input_tokens=250_000, output_tokens=1000)
    # input rate sube de 1.25 a 2.50 → input_usd se duplica por token
    assert high["cost_input_usd"] > low["cost_input_usd"]
    assert high["cost_input_usd"] == round(250_000 / 1e6 * 2.50, 6)


def test_tier_no_afecta_prompts_chicos():
    """Certamen 2 (~5-15K tokens) jamás cruza el umbral."""
    bd = compute_cost("gemini-3.1-pro-preview", input_tokens=15_000, output_tokens=2000)
    p = MODEL_PRICING["gemini-3.1-pro-preview"]
    assert bd["cost_input_usd"] == round(15_000 / 1e6 * p.input_per_mtok, 6)
