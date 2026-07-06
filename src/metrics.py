"""
src/metrics.py
==============
Utilidades de métricas listas para usar en notebooks Jupyter de análisis de
resultados. Toma como input un `experiment_log.jsonl` (o varios concatenados) y
produce indicadores académicos de acuerdo IA vs. humano:

  - MAE / RMSE / Pearson / Spearman vs ground-truth (profesor y ayudante).
  - Cohen's κ ponderado (calibración inter-calificadores).
  - Bland-Altman: mean_diff, sd_diff, limits of agreement.
  - Correlación intercorrida (estabilidad del modelo: misma config N veces).
  - Análisis por criterio (acuerdo a nivel rúbrica, no solo total).
  - Tasas de fallo por modelo (idioma incorrecto, penalización doble, schema
    inválido).
  - Resumen costo-acuerdo para una matriz de decisión.

Las correlaciones, MAE, RMSE y Cohen's κ se delegan a `src/scoring.py` para no
duplicar implementación. Allá son wrappers thin sobre `scipy.stats` y
`sklearn.metrics` (correlaciones exactas, kappa con pesos lineales/cuadráticos).
Para tests inferenciales formales (Friedman, ANOVA-RM, Wilcoxon, t-Student
pareado, post-hoc Holm-Bonferroni) usar directamente `scipy.stats` y `pingouin`
desde el notebook — están en `pyproject.toml` como dependencias del proyecto.

Uso típico
----------
    import pandas as pd
    from src.metrics import (
        load_experiment_log,
        load_ground_truth,
        merge_with_ground_truth,
        agreement_metrics,
        bland_altman,
        intercorrida_metrics,
        per_criterion_metrics,
        failure_mode_rates,
        cost_summary,
    )

    df = load_experiment_log("results/prueba/experiment_log.jsonl")
    gt = load_ground_truth("data/ground_truth/demo/teacher_grades.csv")
    df = merge_with_ground_truth(df, gt, source="teacher")

    print(agreement_metrics(df, gt_col="ground_truth_prof_total"))
    print(bland_altman(df, llm_col="parsed_score_total", gt_col="ground_truth_prof_total"))
    print(intercorrida_metrics(df))
    print(per_criterion_metrics(df, source="teacher"))
    print(failure_mode_rates(df))
    print(cost_summary(df))
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Union

import pandas as pd

from .scoring import ScoreComparator, _pearson, _spearman, _cohen_kappa


PathLike = Union[str, Path]


# =============================================================================
# Carga de archivos
# =============================================================================
def load_experiment_log(*paths: PathLike) -> pd.DataFrame:
    """
    Carga uno o varios `experiment_log.jsonl` y los concatena en un solo
    DataFrame. Pensado para combinar múltiples corridas o múltiples runs.

    Si una columna no existe en alguno de los archivos, queda como NaN.
    """
    frames = []
    for p in paths:
        path = Path(p)
        if not path.exists():
            raise FileNotFoundError(path)
        df = pd.read_json(path, lines=True)
        df["_source_log"] = str(path)
        frames.append(df)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True, sort=False)


def load_ground_truth(path: PathLike) -> pd.DataFrame:
    """
    Carga `teacher_grades.csv` o `ta_grades.csv`. Asume que la primera columna
    es `student_id` (string '001', '022', ...). El zfill se aplica para que el
    merge contra `experiment_log.student_id` no se rompa por tipo numérico.
    """
    df = pd.read_csv(path, dtype={"student_id": str})
    if "student_id" in df.columns:
        df["student_id"] = df["student_id"].astype(str).str.zfill(3)
    return df


def merge_with_ground_truth(
    df_log: pd.DataFrame,
    df_gt: pd.DataFrame,
    source: str = "teacher",
) -> pd.DataFrame:
    """
    Merge del log de experimentos con el ground truth por `student_id`.

    `source`: 'teacher' o 'ta'. Renombra `<source>_total` a
    `ground_truth_<prof|ayud>_total` para alinearse con experiment_log.
    """
    if "student_id" not in df_log.columns:
        raise ValueError("df_log no tiene columna `student_id` — verifica que "
                         "experiment_log se haya generado con la versión nueva.")
    if "student_id" not in df_gt.columns:
        raise ValueError("df_gt no tiene columna `student_id`.")

    rename_total = {
        "teacher_total": "ground_truth_prof_total",
        "ta_total":      "ground_truth_ayud_total",
    }
    df_gt = df_gt.rename(columns=rename_total)
    return df_log.merge(df_gt, on="student_id", how="left", suffixes=("", f"_{source}_dup"))


# =============================================================================
# Métricas de acuerdo LLM vs humano (totales)
# =============================================================================
def agreement_metrics(
    df: pd.DataFrame,
    llm_col: str = "parsed_score_total",
    gt_col: str = "ground_truth_prof_total",
    tolerance: float = 5.0,
    rounding: Optional[int] = 0,
) -> Dict[str, float]:
    """
    Devuelve dict con MAE, RMSE, Pearson, Spearman, Cohen's κ (lineal y
    cuadrático), accuracy@tolerance.

    Filtra filas con NaN en cualquiera de las dos columnas antes de calcular.
    Usa `ScoreComparator` de `src/scoring.py` para no duplicar implementación.
    """
    pairs = df[[llm_col, gt_col]].dropna()
    if pairs.empty:
        return {"n": 0}
    comp = ScoreComparator(tolerance=tolerance, rounding=rounding)
    for _, row in pairs.iterrows():
        comp.add(predicted=float(row[llm_col]), actual=float(row[gt_col]))
    return comp.metrics()


# =============================================================================
# Bland-Altman
# =============================================================================
def bland_altman(
    df: pd.DataFrame,
    llm_col: str = "parsed_score_total",
    gt_col: str = "ground_truth_prof_total",
    z: float = 1.96,
) -> Dict[str, Any]:
    """
    Calcula los estadísticos del gráfico de Bland-Altman (acuerdo entre dos
    métodos de medición), estándar en validación de instrumentos clínicos
    y aplicable directo a "LLM vs humano":

      - mean_diff:      sesgo sistemático (LLM - humano). Si > 0, el LLM puntúa
                        en promedio más alto que el humano.
      - sd_diff:        desviación estándar de las diferencias.
      - limits_of_agreement: [mean_diff - z*sd, mean_diff + z*sd]. Por convención
                        z=1.96 → 95% de los pares quedan dentro.
      - n:              número de pares válidos.

    Para graficar:
        plot.scatter(x=(df[llm_col]+df[gt_col])/2, y=df[llm_col]-df[gt_col])
        ejes horizontales en mean_diff, LoA superior, LoA inferior.
    """
    pairs = df[[llm_col, gt_col]].dropna()
    if pairs.empty:
        return {"n": 0}
    diff = pairs[llm_col] - pairs[gt_col]
    md = float(diff.mean())
    sd = float(diff.std(ddof=1)) if len(diff) > 1 else 0.0
    return {
        "n":          int(len(pairs)),
        "mean_diff":  md,
        "sd_diff":    sd,
        "loa_lower":  md - z * sd,
        "loa_upper":  md + z * sd,
        "z":          z,
    }


# =============================================================================
# Estabilidad intercorrida (misma config corrida N veces)
# =============================================================================
def intercorrida_metrics(
    df: pd.DataFrame,
    score_col: str = "parsed_score_total",
    group_cols: Sequence[str] = ("transcription_id", "model", "scenario", "prompt_version", "temperature"),
) -> pd.DataFrame:
    """
    Estabilidad del modelo: para cada combinación única de (config × estudiante),
    calcula media, sd, min, max y rango del puntaje LLM a través de las N
    repeticiones (`repetition_idx`).

    Si solo hay 1 repetición por grupo, sd = 0 y rango = 0 (no hay variabilidad
    medible). Útil para cuantificar:
      - Cuán determinista es cada modelo a temperatura X (esperado: T=0 → sd≈0).
      - Si el "ruido" del LLM es comparable al "ruido humano"
        (variabilidad inter-calificadores).

    Devuelve DataFrame con una fila por grupo. Para correlaciones intercorrida
    a nivel poblacional, usar `intercorrida_correlation`.
    """
    cols = [c for c in group_cols if c in df.columns]
    if score_col not in df.columns:
        raise KeyError(score_col)
    grouped = df.groupby(list(cols), dropna=False)[score_col].agg(["count", "mean", "std", "min", "max"])
    grouped["range"] = grouped["max"] - grouped["min"]
    grouped = grouped.rename(columns={"count": "n_reps", "std": "sd"})
    return grouped.reset_index()


def intercorrida_correlation(
    df: pd.DataFrame,
    score_col: str = "parsed_score_total",
    group_cols: Sequence[str] = ("transcription_id", "model", "scenario", "prompt_version", "temperature"),
) -> Dict[str, float]:
    """
    Para cada par de repeticiones (r=0 vs r=1, r=0 vs r=2, ...) dentro del
    mismo grupo, calcula la correlación de Pearson y Spearman entre los
    puntajes. Devuelve la **mediana** de las correlaciones obtenidas.

    Interpretación: si Pearson(r0,r1) ≈ 1.0, el modelo es perfectamente
    consistente a esa configuración. Si baja, hay ruido intrínseco.

    Devuelve dict con `pearson_median`, `spearman_median`, `n_pairs`.
    """
    cols = [c for c in group_cols if c in df.columns]
    if "repetition_idx" not in df.columns:
        return {"n_pairs": 0, "pearson_median": float("nan"), "spearman_median": float("nan")}

    pearson_vals: List[float] = []
    spearman_vals: List[float] = []
    pivoted = df.pivot_table(
        index=cols, columns="repetition_idx", values=score_col, aggfunc="first"
    )
    rep_cols = sorted(pivoted.columns)
    if len(rep_cols) < 2:
        return {"n_pairs": 0, "pearson_median": float("nan"), "spearman_median": float("nan")}

    for i in range(len(rep_cols)):
        for j in range(i + 1, len(rep_cols)):
            sub = pivoted[[rep_cols[i], rep_cols[j]]].dropna()
            if len(sub) < 2:
                continue
            x = sub[rep_cols[i]].tolist()
            y = sub[rep_cols[j]].tolist()
            try:
                pearson_vals.append(_pearson(x, y))
                spearman_vals.append(_spearman(x, y))
            except Exception:
                continue

    def _median(vals: List[float]) -> float:
        vals = [v for v in vals if v == v]  # filtra NaN
        if not vals:
            return float("nan")
        vals = sorted(vals)
        n = len(vals)
        return vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2

    return {
        "n_pairs":         len(pearson_vals),
        "pearson_median":  _median(pearson_vals),
        "spearman_median": _median(spearman_vals),
    }


# =============================================================================
# Análisis por criterio (no solo puntaje total)
# =============================================================================
def per_criterion_metrics(
    df: pd.DataFrame,
    source: str = "teacher",
    llm_col: str = "scores_by_criterion_numeric",
    rounding: Optional[int] = 0,
) -> pd.DataFrame:
    """
    Para cada criterio (C1-1, C2-1, ...) calcula MAE, RMSE, Pearson y Cohen's
    κ ponderado entre el puntaje LLM y el ground truth correspondiente.

    Requiere que `df` tenga las columnas:
      - `scores_by_criterion_numeric` (dict C → score numérico)
      - `ground_truth_<prof|ayud>_by_criterion` (dict C → score)

    Si `ground_truth_*_by_criterion` está vacío en todos los rows, devuelve
    DataFrame vacío (típico hoy: el ground truth per-criterio se carga aparte).

    Devuelve un DataFrame con 1 fila por criterio.
    """
    gt_col = f"ground_truth_{'prof' if source == 'teacher' else 'ayud'}_by_criterion"
    if llm_col not in df.columns or gt_col not in df.columns:
        return pd.DataFrame()

    rows: List[Dict[str, Any]] = []
    # Junta todos los pares (criterio_id, llm_score, gt_score)
    pair_buckets: Dict[str, List[tuple]] = {}
    for _, r in df.iterrows():
        llm_dict = r[llm_col] or {}
        gt_dict = r[gt_col] or {}
        if not isinstance(llm_dict, dict) or not isinstance(gt_dict, dict):
            continue
        for cid, llm_val in llm_dict.items():
            if llm_val is None:
                continue
            gt_val = gt_dict.get(cid)
            if gt_val is None:
                continue
            try:
                pair_buckets.setdefault(cid, []).append((float(llm_val), float(gt_val)))
            except (TypeError, ValueError):
                continue

    for cid, pairs in pair_buckets.items():
        if not pairs:
            continue
        comp = ScoreComparator(tolerance=10.0, rounding=rounding)
        for p, a in pairs:
            comp.add(p, a)
        m = comp.metrics()
        m["criterion"] = cid
        rows.append(m)

    if not rows:
        return pd.DataFrame()
    df_out = pd.DataFrame(rows)
    cols = ["criterion"] + [c for c in df_out.columns if c != "criterion"]
    return df_out[cols].sort_values("criterion").reset_index(drop=True)


# =============================================================================
# Tasas de fallo por modelo (idioma incorrecto, doble penalización, schema inválido)
# =============================================================================
def failure_mode_rates(
    df: pd.DataFrame,
    by: Sequence[str] = ("model", "scenario"),
) -> pd.DataFrame:
    """
    Para cada combinación `by`, calcula la tasa (%) de:
      - schema_invalid_rate:   % de outputs sin <Reporte>+<propuesta_calificacion>
      - language_wrong_rate:   % de outputs en idioma != es-LA
      - double_penalty_rate:   % con frases de penalización doble
      - parser_fallback_rate:  % donde se usó fallback del parser
      - score_extraction_failure_rate: % con parsed_score_total nulo

    Devuelve DataFrame con 1 fila por grupo + columna `n` (tamaño del grupo).
    """
    cols = [c for c in by if c in df.columns]
    if not cols:
        return pd.DataFrame()

    def _rate(s: pd.Series) -> float:
        if s.empty:
            return float("nan")
        # NaN → asumido False (no observado)
        return float(s.fillna(False).astype(bool).sum()) / len(s)

    g = df.groupby(list(cols), dropna=False)
    rows = []
    for keys, sub in g:
        if not isinstance(keys, tuple):
            keys = (keys,)
        row = dict(zip(cols, keys))
        row["n"] = len(sub)
        row["schema_invalid_rate"] = 1.0 - _rate(sub.get("schema_valid", pd.Series(dtype=bool)))
        row["language_wrong_rate"] = float((sub.get("output_language", pd.Series(dtype=str)).fillna("") != "es-LA").mean())
        row["double_penalty_rate"] = _rate(sub.get("double_penalty_detected", pd.Series(dtype=bool)))
        row["parser_fallback_rate"] = _rate(sub.get("parser_fallback_used", pd.Series(dtype=bool)))
        row["score_extraction_failure_rate"] = float(sub.get("parsed_score_total", pd.Series()).isna().mean())
        rows.append(row)
    return pd.DataFrame(rows)


# =============================================================================
# Resumen costo-acuerdo (alimenta la matriz de decisión institucional)
# =============================================================================
def cost_summary(
    df: pd.DataFrame,
    by: Sequence[str] = ("model", "scenario"),
    gt_col: str = "ground_truth_prof_total",
    llm_col: str = "parsed_score_total",
) -> pd.DataFrame:
    """
    Por cada (modelo × escenario): costo medio USD, tiempo medio, tokens
    medios, MAE vs profesor, Pearson vs profesor.

    Es el insumo directo de una **matriz de decisión costo-acuerdo**
    (comparar modelos por su balance entre costo y exactitud).
    """
    cols = [c for c in by if c in df.columns]
    if not cols:
        return pd.DataFrame()
    rows = []
    for keys, sub in df.groupby(list(cols), dropna=False):
        if not isinstance(keys, tuple):
            keys = (keys,)
        row = dict(zip(cols, keys))
        row["n"] = len(sub)
        row["cost_total_usd_mean"] = float(sub.get("cost_total_usd", pd.Series()).mean())
        row["cost_total_usd_sum"]  = float(sub.get("cost_total_usd", pd.Series()).sum())
        row["duration_s_mean"]     = float(sub.get("duration_seconds", pd.Series()).mean())
        row["tokens_total_mean"]   = float(sub.get("tokens_total", pd.Series()).mean())
        row["tokens_per_second_mean"] = float(sub.get("tokens_per_second", pd.Series()).mean())
        # MAE y Pearson vs profesor
        m = agreement_metrics(sub, llm_col=llm_col, gt_col=gt_col)
        row["mae_vs_prof"]     = m.get("mae")
        row["pearson_vs_prof"] = m.get("pearson")
        rows.append(row)
    return pd.DataFrame(rows)


__all__ = [
    "load_experiment_log",
    "load_ground_truth",
    "merge_with_ground_truth",
    "agreement_metrics",
    "bland_altman",
    "intercorrida_metrics",
    "intercorrida_correlation",
    "per_criterion_metrics",
    "failure_mode_rates",
    "cost_summary",
]
