"""
src/scoring.py
==============
Extracción de puntajes desde el texto libre de un análisis técnico y
comparación contra notas humanas reales.

Diseño
------
El LLM produce análisis técnicos en formato libre (Markdown/XML/JSON), por lo
que primero hay que **extraer** un número (puntaje total, o lista de puntajes
por criterio) antes de poder comparar contra ground-truth.

Se ofrecen tres extractores:

  - ``RegexScoreExtractor``: busca patrones tipo "Nota: 5.8", "Total: 6,2/7",
    "Score = 4.5". Configurable por regex y escala.
  - ``TagScoreExtractor``: si el prompt pidió ``<score>X</score>``, extrae
    el contenido del tag.
  - ``JsonScoreExtractor``: si el prompt pidió JSON con campo "score".

Para combinar/promediar puntajes por criterio se usa ``CriteriaAggregator``.

Métricas implementadas (apoyadas en scipy y scikit-learn):

  - MAE (Mean Absolute Error) — implementación trivial en stdlib
  - RMSE (Root Mean Square Error) — implementación trivial en stdlib
  - Pearson correlation — `scipy.stats.pearsonr`
  - Spearman correlation — `scipy.stats.spearmanr`
  - Cohen's kappa (con pesos opcionales) — `sklearn.metrics.cohen_kappa_score`
  - accuracy_within_tolerance: % de predicciones dentro de ±tolerancia
  - confusion_matrix: tabla cruzada predicho × real (para puntajes ordinales)

Uso típico
----------
    from src.scoring import RegexScoreExtractor, ScoreComparator

    extractor = RegexScoreExtractor()       # default scale=(0, 100), sin reescalar
    extractor.extract("La nota final es 78/100 puntos.")  # → 78.0

    comp = ScoreComparator(tolerance=5.0)   # ±5 puntos sobre 100
    comp.add(predicted=78, actual=80)
    comp.add(predicted=42, actual=40)
    ...
    print(comp.metrics())
    # {'n': 2, 'mae': 2.0, 'rmse': 2.0, 'pearson': 1.0, 'spearman': 1.0,
    #  'cohen_kappa': 1.0, 'within_tol_5': 1.0}

Para integrarlo con el pipeline:

    from src.pipeline import analyze
    from src.scoring import RegexScoreExtractor, ScoreComparator
    from src.store import RunStore

    extractor = RegexScoreExtractor()        # 0-100 directo, NO reescala
    comp = ScoreComparator(tolerance=5.0)

    with RunStore("results/exp001") as store:
        for student_id, true_grade in human_grades.items():
            record = analyze(...)
            store.save(record)
            predicted = extractor.extract(record.raw_response)
            if predicted is not None:
                comp.add(predicted=predicted, actual=true_grade,
                         tag=f"student:{student_id}")

    print(comp.metrics())
    df = comp.to_dataframe()
"""
from __future__ import annotations

import json
import math
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from scipy import stats as _scipy_stats
from sklearn.metrics import cohen_kappa_score as _sk_cohen_kappa

from .models import Transcription


# =============================================================================
# Extractores de puntaje
# =============================================================================
class ScoreExtractor(ABC):
    """Interfaz: dado un texto, devuelve un float (puntaje) o None si no encuentra."""

    @abstractmethod
    def extract(self, text: str) -> Optional[float]:
        ...

    def extract_from_record(self, record: Transcription) -> Optional[float]:
        """Atajo: aplica el extractor sobre record.reviewed_text o raw_response."""
        text = record.reviewed_text or record.raw_response or ""
        return self.extract(text)


# Patrón por defecto: captura "Nota: 5,8", "Total: 6.2/7", "Score=4.5", "5.8/7", etc.
# El orden importa: el primero que matchea gana.
DEFAULT_SCORE_PATTERNS = [
    # Caso PRIORITARIO (formato del prompt CoT del proyecto):
    #   "Total: 5.5 / 7"   "Total: 5,5/7,0"   "Total: 18 / 20"
    # Captura tanto numerador como denominador para que la lógica del extractor
    # pueda normalizar a la escala objetivo.
    r"(?:total|nota\s+final|calificaci[oó]n\s+final|puntaje\s+final)\s*[:=]?\s*"
    r"(\d+(?:[.,]\d+)?)\s*/\s*(\d+(?:[.,]\d+)?)",
    # "Nota final: 5.8", "Calificación = 6,2", "Score: 4.5", "Total: 7" (sin denominador)
    r"(?:nota(?:\s+final)?|calificaci[oó]n|puntaje|score|total|grade)\s*[:=]\s*(\d+(?:[.,]\d+)?)",
    # "5.8/7", "6,2 / 7"  → se queda con el numerador
    r"\b(\d+(?:[.,]\d+)?)\s*/\s*\d+(?:[.,]\d+)?\s*(?:pts?|puntos?)?",
    # Último recurso: cualquier número decimal aislado precedido por palabra clave
    r"(?:obtiene|alcanza|merece|resultado|final)\D{0,15}(\d+(?:[.,]\d+)?)",
]


class RegexScoreExtractor(ScoreExtractor):
    """
    Busca patrones regex en el texto y devuelve el primer match como float.

    Args:
        patterns: lista de regex; se prueban en orden hasta encontrar uno.
                  El patrón puede capturar UN grupo (puntaje obtenido) o DOS
                  (puntaje obtenido y máximo, e.g. "Total: X / Y").
        scale:   rango (min, max) esperado del puntaje. Default (0, 100).
                 El proyecto trabaja siempre sobre 100 puntos.
        normalize_to_scale: DEPRECATED en este proyecto. Default False.
                 Mantener False asegura que `78 / 100` quede como 78.0 sin
                 reescalas a otra escala (ej. 1-7). Solo se activa si el
                 usuario lo pide explícitamente.
        flags:   flags de re. Default: re.IGNORECASE | re.UNICODE | re.DOTALL.
    """

    def __init__(
        self,
        patterns: Optional[Sequence[str]] = None,
        scale: Tuple[float, float] = (0.0, 100.0),
        normalize_to_scale: bool = False,
        flags: int = re.IGNORECASE | re.UNICODE | re.DOTALL,
    ):
        self.patterns = [re.compile(p, flags) for p in (patterns or DEFAULT_SCORE_PATTERNS)]
        self.scale = scale
        self.normalize_to_scale = normalize_to_scale

    def extract(self, text: str) -> Optional[float]:
        if not text:
            return None
        lo, hi = self.scale
        for pat in self.patterns:
            # Recorre AL REVÉS para preferir el último match (suele ser el "Total")
            matches = list(pat.finditer(text))
            for m in reversed(matches):
                raw_num = m.group(1).replace(",", ".")
                try:
                    val = float(raw_num)
                except ValueError:
                    continue

                # ¿Capturó también el denominador (X / Y)?
                denom: Optional[float] = None
                if m.lastindex and m.lastindex >= 2 and m.group(2):
                    try:
                        denom = float(m.group(2).replace(",", "."))
                    except ValueError:
                        denom = None

                if denom and denom > 0:
                    # Normaliza X/Y a la escala objetivo si está activo y Y != hi
                    if self.normalize_to_scale and abs(denom - hi) > 1e-9:
                        scaled = val * hi / denom
                        if lo <= scaled <= hi:
                            return round(scaled, 4)
                    elif abs(denom - hi) < 1e-9 and lo <= val <= hi:
                        # Solo aceptar val si el denominador coincide con la
                        # escala objetivo. Esto evita que un "5,5/7" (escala
                        # chilena) se confunda con un puntaje 0-100.
                        return val
                    # Si denom > 0 pero ≠ hi y no se permite normalizar, se
                    # ignora silenciosamente este match y se sigue buscando.
                else:
                    if lo <= val <= hi:
                        return val
        return None


class TotalScoreExtractor(ScoreExtractor):
    """
    Extractor especializado para el formato del prompt CoT del proyecto:

        <propuesta_calificacion>
            - C1 (5 %): 100 ptos -> 5.0
            - C2 (20 %): 80 ptos -> 16.0
            ...
            Total: puntaje obtenido / puntaje máximo.
        </propuesta_calificacion>

    Estrategia (v2):
      1. Acota la búsqueda al bloque ``<propuesta_calificacion>`` (o al texto
         completo si no aparece el tag).
      2. **Regla 1 (jerarquía de etiquetas)**. Identifica candidatos a puntaje
         total en dos niveles de confianza:

         - **Tier 1**: etiquetas inequívocas de escala 0-100 (``Puntaje Total``,
           ``Total``, ``Puntaje Final``, ``PUNTAJE TOTAL``, ``Total Puntaje``).
         - **Tier 2**: etiquetas ambiguas con la escala chilena 1-7
           (``Nota Final``, ``Nota Total``, ``Calificación Final``, ``Nota``,
           ``Calificación``, ``score``, ``grade``).

      3. **Regla 3 (validación cruzada con Σ aportes)**. Si dentro del bloque
         se pueden extraer las contribuciones por criterio (``-> X``,
         ``= X`` o ``Aporte: X``), se calcula su suma. Entre los candidatos,
         se prefiere el que coincida con la suma (±0.5 puntos). Esto resuelve
         desambiguaciones del tipo ``Total: 92 ptos. (Nota final: 6,4)``:
         como Σ aportes = 92, se descarta el "6,4" (escala chilena) y se
         devuelve 92.

      4. Si ningún candidato coincide con la suma (o no se pueden extraer
         contribuciones), cae a jerarquía simple: primero Tier 1, luego
         Tier 2, preservando el orden de aparición en el texto.

    Comportamiento conservador en errores aritméticos: si el LLM reporta un
    total inconsistente con su propia suma de aportes y no hay otro candidato
    que coincida con la suma, este extractor devuelve el total reportado tal
    cual (no "corrige" la aritmética del modelo).

    NO reescala por defecto. El proyecto trabaja siempre sobre /100, por lo
    que ``Total: 78 / 100`` devuelve 78.0 directo.
    """

    _BLOCK_PATTERN = re.compile(
        r"<propuesta_calificacion>(.*?)</propuesta_calificacion>",
        re.IGNORECASE | re.DOTALL,
    )

    # Etiquetas Tier 1 — escala 0-100 inequívoca. Orden importa: más
    # específicas primero para evitar matches parciales.
    _TIER1_LABELS = (
        r"puntaje\s+total\s+final",
        r"puntaje\s+total",
        r"puntaje\s+final",
        r"total\s+puntaje",
        r"total",
        r"puntaje",
    )
    # Etiquetas Tier 2 — pueden ser escala chilena 1-7 o /100, ambiguo.
    _TIER2_LABELS = (
        r"nota\s+total",
        r"nota\s+final",
        r"calificaci[oó]n\s+final",
        r"calificaci[oó]n",
        r"nota",
        r"score",
        r"grade",
    )

    @staticmethod
    def _build_label_pattern(labels: Tuple[str, ...]) -> "re.Pattern[str]":
        # Etiqueta (tolera markdown bold), separador ":" o "=" obligatorio
        # (evita falsos positivos con prosa), número con coma o punto decimal,
        # denominador opcional "/Y".
        alt = "|".join(labels)
        return re.compile(
            rf"(?:\*{{0,2}})\s*(?:{alt})\s*(?:\*{{0,2}})\s*[:=]\s*"
            rf"\**\s*(-?\d+(?:[.,]\d+)?)\s*\**\s*"
            rf"(?:/\s*(\d+(?:[.,]\d+)?))?",
            re.IGNORECASE | re.UNICODE,
        )

    _TIER1_PATTERN: "re.Pattern[str]"
    _TIER2_PATTERN: "re.Pattern[str]"

    # Heurísticas para extraer contribuciones por criterio
    _CRIT_LINE_PATTERN = re.compile(
        r"^\s*(?:[-*]\s+|\*\s+)?\*{0,2}\s*(C\d+)\b(.*)$",
        re.IGNORECASE | re.MULTILINE,
    )
    _CONTRIB_MARKER = re.compile(
        r"(?:->|→|=|aporte\s*:?|aporta\s*:?)\s*\**\s*(-?\d+(?:[.,]\d+)?)",
        re.IGNORECASE,
    )
    _TABLE_ROW_PATTERN = re.compile(
        r"^\s*\|\s*\*{0,2}\s*(C\d+)\b",
        re.IGNORECASE | re.MULTILINE,
    )
    _NUMBER_RE = re.compile(r"-?\d+(?:[.,]\d+)?")

    def __init__(
        self,
        scale: Tuple[float, float] = (0.0, 100.0),
        normalize_to_scale: bool = False,
        block_tag: str = "propuesta_calificacion",
    ):
        self.scale = scale
        self.normalize_to_scale = normalize_to_scale
        if block_tag != "propuesta_calificacion":
            self._BLOCK_PATTERN = re.compile(
                rf"<{re.escape(block_tag)}>(.*?)</{re.escape(block_tag)}>",
                re.IGNORECASE | re.DOTALL,
            )

    @staticmethod
    def _fnum(s: str) -> float:
        return float(str(s).replace(",", "."))

    @staticmethod
    def _strip_parens(s: str) -> str:
        """Quita el contenido de paréntesis balanceados de un nivel.
        Necesario para no confundir números como ``T_1``, ``m_2`` o
        explicaciones (``(Penalizado por...)``) con la contribución del
        criterio.
        """
        out: List[str] = []
        depth = 0
        for ch in s:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            elif depth == 0:
                out.append(ch)
        return "".join(out)

    @classmethod
    def _extract_contributions(cls, scope: str) -> dict:
        """Devuelve ``{cid: aporte}`` con tantos criterios como se hayan
        podido parsear. Para cada línea con un criterio ``Cn``:

          1. Prioriza el último marcador ``->``, ``=`` o ``Aporte:`` seguido
             de un número (limpio, sin ambigüedad).
          2. Si no hay marcador, toma el último número de la línea después
             de remover paréntesis explicativos.
          3. Adicionalmente acepta filas de tabla pipe ``| Cn | ... | aporte |``.
        """
        results: dict = {}
        for m in cls._CRIT_LINE_PATTERN.finditer(scope):
            cid = m.group(1).upper()
            if cid in results:
                continue
            rest = m.group(2)
            last_marker = None
            for mm in cls._CONTRIB_MARKER.finditer(rest):
                last_marker = mm
            if last_marker is not None:
                try:
                    results[cid] = cls._fnum(last_marker.group(1))
                    continue
                except (ValueError, TypeError):
                    pass
            cleaned = cls._strip_parens(rest)
            nums = cls._NUMBER_RE.findall(cleaned)
            if nums:
                try:
                    results[cid] = cls._fnum(nums[-1])
                except (ValueError, TypeError):
                    pass
        # Tablas markdown tipo pipe
        for m in cls._TABLE_ROW_PATTERN.finditer(scope):
            cid = m.group(1).upper()
            if cid in results:
                continue
            line_start = scope.rfind("\n", 0, m.start()) + 1
            line_end = scope.find("\n", m.start())
            line = scope[line_start:line_end if line_end > 0 else None]
            parts = [p.strip().strip("*") for p in line.strip().strip("|").split("|")]
            nums: List[float] = []
            for p in parts:
                mm = re.fullmatch(r"-?\d+(?:[.,]\d+)?", p)
                if mm:
                    try:
                        nums.append(cls._fnum(mm.group(0)))
                    except (ValueError, TypeError):
                        pass
            if nums:
                results[cid] = nums[-1]
        return results

    def _collect_candidates(
        self, scope: str
    ) -> List[Tuple[float, Optional[float], int]]:
        """Devuelve lista de ``(valor, denom_o_None, tier)`` en orden de
        aparición. Solo incluye candidatos cuyo valor (post-reescalado
        opcional) cae dentro de ``self.scale``.
        """
        lo, hi = self.scale
        out: List[Tuple[float, Optional[float], int]] = []
        for tier, pattern in [(1, self._TIER1_PATTERN), (2, self._TIER2_PATTERN)]:
            for m in pattern.finditer(scope):
                try:
                    raw_val = self._fnum(m.group(1))
                except (ValueError, TypeError):
                    continue
                denom: Optional[float] = None
                if m.lastindex and m.lastindex >= 2 and m.group(2):
                    try:
                        denom = self._fnum(m.group(2))
                    except (ValueError, TypeError):
                        denom = None
                effective = raw_val
                if denom and denom > 0:
                    if self.normalize_to_scale and abs(denom - hi) > 1e-9:
                        effective = round(raw_val * hi / denom, 4)
                    elif not (lo <= raw_val <= hi):
                        continue
                if not (lo <= effective <= hi):
                    continue
                out.append((effective, denom, tier))
        return out

    def extract(self, text: str) -> Optional[float]:
        if not text:
            return None

        # 1) Acotar al bloque <propuesta_calificacion> si existe
        block_match = self._BLOCK_PATTERN.search(text)
        scope = block_match.group(1) if block_match else text

        # 2) Candidatos a puntaje total (Regla 1: jerarquía de etiquetas)
        candidates = self._collect_candidates(scope)
        if not candidates:
            return None

        # 3) Validación cruzada con Σ aportes (Regla 3)
        contribs = self._extract_contributions(scope)
        sum_contribs: Optional[float] = None
        # Tolerante: con 4+ contribuciones ya hay señal suficiente
        if len(contribs) >= 4:
            sum_contribs = round(sum(contribs.values()), 4)

        if sum_contribs is not None:
            close = [c for c in candidates if abs(c[0] - sum_contribs) <= 0.5]
            if close:
                # Entre candidatos consistentes con la suma, preferir Tier 1
                close.sort(key=lambda c: c[2])
                return close[0][0]

        # 4) Fallback: jerarquía simple (Tier 1 antes que Tier 2, orden
        #    de aparición preservado por sort stable)
        candidates.sort(key=lambda c: c[2])
        return candidates[0][0]


# Inicialización diferida de los patrones compilados (post-definición de
# clase, para poder usar los tuples de etiquetas como argumento).
TotalScoreExtractor._TIER1_PATTERN = TotalScoreExtractor._build_label_pattern(
    TotalScoreExtractor._TIER1_LABELS
)
TotalScoreExtractor._TIER2_PATTERN = TotalScoreExtractor._build_label_pattern(
    TotalScoreExtractor._TIER2_LABELS
)


class TagScoreExtractor(ScoreExtractor):
    """Extrae el contenido numérico de un tag XML, e.g. <score>5.8</score>."""

    def __init__(self, tag: str = "score", scale: Tuple[float, float] = (0.0, 100.0)):
        self.pattern = re.compile(
            rf"<{re.escape(tag)}>\s*(\d+(?:[.,]\d+)?)\s*</{re.escape(tag)}>",
            re.IGNORECASE | re.DOTALL,
        )
        self.scale = scale

    def extract(self, text: str) -> Optional[float]:
        if not text:
            return None
        m = self.pattern.search(text)
        if not m:
            return None
        try:
            val = float(m.group(1).replace(",", "."))
        except ValueError:
            return None
        lo, hi = self.scale
        return val if lo <= val <= hi else None


class JsonScoreExtractor(ScoreExtractor):
    """Extrae un campo numérico de un JSON embebido (o el cuerpo completo)."""

    def __init__(self, field: str = "score", scale: Tuple[float, float] = (0.0, 100.0)):
        self.field = field
        self.scale = scale

    def extract(self, text: str) -> Optional[float]:
        if not text:
            return None
        # Intenta parse directo
        candidates: List[dict] = []
        try:
            obj = json.loads(text.strip())
            if isinstance(obj, dict):
                candidates.append(obj)
        except json.JSONDecodeError:
            # Busca un objeto JSON embebido en el texto
            for m in re.finditer(r"\{[^{}]*\}", text, re.DOTALL):
                try:
                    obj = json.loads(m.group(0))
                    if isinstance(obj, dict):
                        candidates.append(obj)
                except json.JSONDecodeError:
                    continue

        for obj in candidates:
            if self.field in obj:
                try:
                    val = float(obj[self.field])
                except (TypeError, ValueError):
                    continue
                lo, hi = self.scale
                if lo <= val <= hi:
                    return val
        return None


# =============================================================================
# Agregador de criterios (cuando el LLM puntúa por criterio en vez de un total)
# =============================================================================
@dataclass
class CriteriaAggregator:
    """
    Agrega múltiples puntajes por criterio en un puntaje total.

    Modos:
      - "sum":      suma directa
      - "mean":     promedio aritmético
      - "weighted": promedio ponderado (requiere weights)
    """

    mode: str = "mean"
    weights: Optional[Sequence[float]] = None

    def aggregate(self, scores: Sequence[float]) -> float:
        if not scores:
            return 0.0
        if self.mode == "sum":
            return float(sum(scores))
        if self.mode == "mean":
            return float(sum(scores) / len(scores))
        if self.mode == "weighted":
            if not self.weights or len(self.weights) != len(scores):
                raise ValueError("weighted mode requires weights of same length as scores.")
            num = sum(s * w for s, w in zip(scores, self.weights))
            den = sum(self.weights)
            return float(num / den) if den else 0.0
        raise ValueError(f"Unknown aggregation mode: {self.mode}")


# =============================================================================
# Comparador IA vs Humano
# =============================================================================
@dataclass
class _Pair:
    predicted: float
    actual: float
    tag: Optional[str] = None
    metadata: dict = field(default_factory=dict)


class ScoreComparator:
    """
    Acumula pares (predicho, real) y calcula métricas agregadas.

    Args:
        tolerance: umbral para accuracy_within_tolerance (en unidades de la escala).
        rounding:  si se especifica, redondea ambos valores antes de comparar
                   (útil para Cohen's kappa con puntajes ordinales).
    """

    def __init__(self, tolerance: float = 5.0, rounding: Optional[int] = None):
        self.tolerance = tolerance
        self.rounding = rounding
        self._pairs: List[_Pair] = []

    def add(
        self,
        predicted: float,
        actual: float,
        tag: Optional[str] = None,
        **metadata,
    ) -> None:
        self._pairs.append(_Pair(float(predicted), float(actual), tag=tag, metadata=metadata))

    def add_many(self, pairs: Iterable[Tuple[float, float]]) -> None:
        for p, a in pairs:
            self.add(p, a)

    @property
    def n(self) -> int:
        return len(self._pairs)

    # --- Series internas ---
    def _series(self) -> Tuple[List[float], List[float]]:
        if self.rounding is not None:
            pred = [round(p.predicted, self.rounding) for p in self._pairs]
            act = [round(p.actual, self.rounding) for p in self._pairs]
        else:
            pred = [p.predicted for p in self._pairs]
            act = [p.actual for p in self._pairs]
        return pred, act

    # --- Métricas ---
    def mae(self) -> float:
        pred, act = self._series()
        if not pred:
            return float("nan")
        return sum(abs(p - a) for p, a in zip(pred, act)) / len(pred)

    def rmse(self) -> float:
        pred, act = self._series()
        if not pred:
            return float("nan")
        return math.sqrt(sum((p - a) ** 2 for p, a in zip(pred, act)) / len(pred))

    def pearson(self) -> float:
        pred, act = self._series()
        if len(pred) < 2:
            return float("nan")
        return _pearson(pred, act)

    def spearman(self) -> float:
        pred, act = self._series()
        if len(pred) < 2:
            return float("nan")
        return _spearman(pred, act)

    def cohen_kappa(self, weights: Optional[str] = None) -> float:
        """
        Cohen's kappa para puntajes discretizados.

        weights:
          - None     → kappa simple
          - "linear" → penalización lineal de desacuerdos
          - "quadratic" → penalización cuadrática (recomendado para ordinales)
        """
        pred, act = self._series()
        if not pred:
            return float("nan")
        # Si no se redondea, redondea a entero para discretizar.
        if self.rounding is None:
            pred = [round(x) for x in pred]
            act = [round(x) for x in act]
        return _cohen_kappa(pred, act, weights=weights)

    def icc(self, icc_type: str = "ICC(A,1)") -> float:
        """
        Intraclass Correlation Coefficient para puntajes continuos.

        Más apropiado que `cohen_kappa` cuando los puntajes están en
        escala continua (0-100) y no hay un número pequeño de categorías
        ordinales claras. ICC(2,1) en notación de Shrout & Fleiss = ICC(A,1)
        en pingouin (absolute agreement, single rater, two-way random)
        es el estándar para validar acuerdo entre dos evaluadores cuando
        ambos califican a TODOS los sujetos.

        Devuelve `nan` si no hay suficientes pares o si pingouin no está
        disponible.

        Referencia: Koo & Li (2016), "A Guideline of Selecting and
        Reporting Intraclass Correlation Coefficients for Reliability
        Research".
        """
        pred, act = self._series()
        if len(pred) < 3:
            return float("nan")
        try:
            import pingouin as _pg
        except ImportError:
            return float("nan")
        # pingouin.intraclass_corr espera formato long: 1 fila por (rater, target)
        n = len(pred)
        long_df = pd.DataFrame({
            "target": list(range(n)) * 2,
            "rater":  ["llm"] * n + ["human"] * n,
            "score":  list(pred) + list(act),
        })
        try:
            res = _pg.intraclass_corr(
                data=long_df, targets="target", raters="rater", ratings="score",
            )
            row = res[res["Type"] == icc_type]
            if row.empty:
                return float("nan")
            return float(row["ICC"].iloc[0])
        except Exception:
            return float("nan")

    def accuracy_within_tolerance(self, tolerance: Optional[float] = None) -> float:
        tol = tolerance if tolerance is not None else self.tolerance
        pred, act = self._series()
        if not pred:
            return float("nan")
        hits = sum(1 for p, a in zip(pred, act) if abs(p - a) <= tol)
        return hits / len(pred)

    def confusion_matrix(self) -> pd.DataFrame:
        """Tabla cruzada predicho × real (puntajes redondeados)."""
        pred, act = self._series()
        if self.rounding is None:
            pred = [round(x) for x in pred]
            act = [round(x) for x in act]
        df = pd.DataFrame({"predicted": pred, "actual": act})
        return pd.crosstab(df["predicted"], df["actual"])

    def metrics(self) -> dict:
        """Diccionario con todas las métricas. Útil para guardar como JSON."""
        return {
            "n": self.n,
            "mae": self.mae(),
            "rmse": self.rmse(),
            "pearson": self.pearson(),
            "spearman": self.spearman(),
            "cohen_kappa_quadratic": self.cohen_kappa(weights="quadratic"),
            "cohen_kappa_linear": self.cohen_kappa(weights="linear"),
            "cohen_kappa_simple": self.cohen_kappa(weights=None),
            "icc2": self.icc(icc_type="ICC(A,1)"),
            # Nombre de la key sin .0 al final: si tolerance=5.0, la key es
            # 'within_tol_5' (no 'within_tol_5.0'). Si la tolerancia tiene
            # decimales no triviales (ej. 2.5), se conservan.
            f"within_tol_{int(self.tolerance) if float(self.tolerance).is_integer() else self.tolerance}": self.accuracy_within_tolerance(),
        }

    def to_dataframe(self) -> pd.DataFrame:
        """Devuelve los pares como DataFrame para inspección/gráficos."""
        rows = []
        for p in self._pairs:
            row = {"predicted": p.predicted, "actual": p.actual,
                   "abs_error": abs(p.predicted - p.actual),
                   "signed_error": p.predicted - p.actual,
                   "tag": p.tag}
            row.update(p.metadata)
            rows.append(row)
        return pd.DataFrame(rows)


# =============================================================================
# Wrappers thin sobre scipy/sklearn (mantienen las firmas originales para
# no romper callers como ScoreComparator y src.metrics)
# =============================================================================
def _pearson(x: Sequence[float], y: Sequence[float]) -> float:
    """Coeficiente de Pearson via scipy.stats.pearsonr. Devuelve NaN si la
    varianza de alguna de las series es 0 (scipy emitiría warning)."""
    if len(x) < 2 or len(y) < 2:
        return float("nan")
    arr_x = np.asarray(x, dtype=float)
    arr_y = np.asarray(y, dtype=float)
    if np.std(arr_x) == 0 or np.std(arr_y) == 0:
        return float("nan")
    return float(_scipy_stats.pearsonr(arr_x, arr_y).statistic)


def _spearman(x: Sequence[float], y: Sequence[float]) -> float:
    """Coeficiente de Spearman via scipy.stats.spearmanr."""
    if len(x) < 2 or len(y) < 2:
        return float("nan")
    arr_x = np.asarray(x, dtype=float)
    arr_y = np.asarray(y, dtype=float)
    if np.std(arr_x) == 0 or np.std(arr_y) == 0:
        return float("nan")
    return float(_scipy_stats.spearmanr(arr_x, arr_y).statistic)


def _cohen_kappa(
    pred: Sequence[int], act: Sequence[int], weights: Optional[str] = None
) -> float:
    """
    Cohen's kappa via sklearn.metrics.cohen_kappa_score.
    `weights`: None (simple), "linear" o "quadratic" (recomendado para ordinales).
    """
    if not pred or not act:
        return float("nan")
    return float(_sk_cohen_kappa(act, pred, weights=weights))


__all__ = [
    "ScoreExtractor",
    "RegexScoreExtractor",
    "TotalScoreExtractor",
    "TagScoreExtractor",
    "JsonScoreExtractor",
    "CriteriaAggregator",
    "ScoreComparator",
]
