"""
src/experiment_log.py
=====================
Schema mínimo del LOG DE EXPERIMENTOS.

Cada llamada al LLM (etapa de análisis técnico) puede producir además del JSON
completo del record una **línea JSONL plana** con los campos clave del
experimento. Esta línea queda como histórico permanente para que después se
pueda hacer:

    df = pd.read_json("results/<run>/experiment_log.jsonl", lines=True)

y armar todas las gráficas de análisis sin tener que abrir los JSON pesados.

Diseño
------
- Una sola línea JSONL por análisis técnico (no por transcripción).
- Se guarda **dentro de la misma carpeta de la corrida** (`<run_root>/`),
  junto a `index.jsonl`, `manifest.json` y `records/` para mantener todo
  ordenado por experimento.
- Los campos no derivables del record (scenario, ground_truth_*, images_attached,
  asignatura, etc.) se reciben como `extra_fields` desde el caller — quien
  conoce el contexto experimental.
- Los campos derivables (puntaje, costo, idioma, schema_valid, etc.) se
  calculan automáticamente con heurísticas explícitas en este módulo.

Schema — todos los campos están presentes; los desconocidos quedan en None
para que `pd.read_json` los detecte como NaN sin perder la columna.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field

from .models import Transcription
from .scoring import TotalScoreExtractor
from .pricing import (
    MODEL_PRICING,
    PRICING_VERIFIED_AT,
    compute_cost,
    estimate_cost_usd_simple,
)


# =============================================================================
# Mapeo nivel rúbrica → puntaje numérico (escala ordinal por defecto).
# Si una evaluación usa otra escala, pasarla via parámetro.
# =============================================================================
DEFAULT_RUBRIC_LEVEL_MAP: Dict[str, float] = {
    "excelente":     100.0,
    "bueno":          80.0,
    "suficiente":     51.0,
    "debe mejorar":   30.0,
    "no aplica":       0.0,
}


def level_to_score(level: str, mapping: Optional[Dict[str, float]] = None) -> Optional[float]:
    """
    Convierte un nivel ordinal de rúbrica ("Excelente", "Bueno", ...) a su
    puntaje numérico en escala 0-100 según `rubrica_niveles.csv`.
    Si el valor ya es numérico, lo devuelve como float.
    """
    if level is None:
        return None
    s = str(level).strip().lower()
    if not s:
        return None
    # Si ya es numérico (ej. "65" o "65,5"), devuélvelo
    try:
        return float(s.replace(",", "."))
    except ValueError:
        pass
    m = (mapping or DEFAULT_RUBRIC_LEVEL_MAP)
    return m.get(s)


def scores_to_numeric(
    scores_by_criterion: Dict[str, str],
    mapping: Optional[Dict[str, float]] = None,
) -> Dict[str, Optional[float]]:
    """Aplica `level_to_score` a cada criterio. Retorna dict id→puntaje (o None)."""
    return {cid: level_to_score(val, mapping) for cid, val in (scores_by_criterion or {}).items()}


# =============================================================================
# Helpers para campos derivados
# =============================================================================
_STUDENT_ID_PATTERN = re.compile(r"(\d{1,4})$")  # captura el ID al final


def extract_student_id(transcription_id: Optional[str]) -> Optional[str]:
    """
    Extrae el sufijo numérico de un transcription_id como 'demo_ID_001'
    → '001'. Devuelve None si no encuentra. Útil para hacer merge contra
    `teacher_grades.csv` y `ta_grades.csv` en notebooks.
    """
    if not transcription_id:
        return None
    m = _STUDENT_ID_PATTERN.search(str(transcription_id))
    if not m:
        return None
    raw = m.group(1)
    # Pad a 3 dígitos para coincidir con student_id del manifest ('001', '022')
    return raw.zfill(3) if len(raw) <= 3 else raw


def hash_text(text: Optional[str]) -> Optional[str]:
    """SHA-256 corto (16 chars) para identificar prompts/inputs idénticos."""
    if not text:
        return None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def compute_repetition_idx(
    log_path: Path,
    transcription_id: Optional[str],
    model: Optional[str],
    scenario: Optional[str],
    prompt_version: Optional[str],
    temperature: Optional[float],
) -> int:
    """
    Cuenta cuántas líneas previas en el JSONL coinciden con la misma
    configuración (transcription_id + model + scenario + prompt + T). Devuelve
    el índice 0-based de la siguiente repetición.

    Si el archivo no existe o no hay matches, devuelve 0 (primera corrida).
    Pensado para correlaciones intercorrida sin tener que recalcular en
    notebook con groupby + cumcount.
    """
    if not log_path.exists():
        return 0
    count = 0
    try:
        with log_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if (
                    obj.get("transcription_id") == transcription_id
                    and obj.get("model") == model
                    and obj.get("scenario") == scenario
                    and obj.get("prompt_version") == prompt_version
                    and obj.get("temperature") == temperature
                ):
                    count += 1
    except OSError:
        return 0
    return count


# =============================================================================
# Compatibilidad hacia atrás: la tabla de tarifas vive ahora en `src/pricing.py`.
# `PRICING_USD_PER_MTOK` se mantiene como vista (model_id -> (input, output))
# para no romper código viejo que la importaba.
# =============================================================================
PRICING_USD_PER_MTOK: Dict[str, Tuple[float, float]] = {
    mid: (mp.input_per_mtok, mp.output_per_mtok)
    for mid, mp in MODEL_PRICING.items()
}


def estimate_cost_usd(model_id: str, in_tokens: int, out_tokens: int) -> Tuple[float, float, float]:
    """
    [LEGACY] Devuelve (cost_input_usd, cost_output_usd, cost_total_usd) usando
    sólo input/output (sin cache ni reasoning). Para el cálculo completo,
    usar `src.pricing.compute_cost(...)`.

    Si el modelo no está en la tabla, devuelve (0.0, 0.0, 0.0) — el wrapper
    moderno `compute_cost()` ya emite warning, así que aquí lo silenciamos
    para no duplicar.
    """
    ci, co, ctot = estimate_cost_usd_simple(model_id, in_tokens, out_tokens)
    return (ci or 0.0, co or 0.0, ctot or 0.0)


# =============================================================================
# Heurísticas sobre el texto de salida del LLM
# =============================================================================
_SPANISH_HINTS = {
    "que", "para", "como", "porque", "según", "criterio", "puntaje",
    "calificación", "rúbrica", "estudiante", "desarrollo", "respuesta",
    "obtiene", "alcanza", "este", "esta", "los", "las", "del",
    "una", "uno", "punto", "ítem", "pero", "cuando",
    "donde", "muy", "más", "menos", "también", "entonces", "además",
    "pues", "aunque", "mientras", "siempre", "nunca", "siguiente",
    "anterior", "correcto", "incorrecto",
    "bueno", "excelente", "suficiente",
}
_ENGLISH_HINTS = {
    "the", "and", "with", "because", "criterion", "score",
    "student", "answer", "obtains", "reaches", "this", "these",
    "from", "should", "would", "could", "however", "therefore",
    "while", "where", "when", "which", "their", "there", "about",
    "correct", "incorrect", "wrong", "right",
}


def detect_output_language(text: str) -> str:
    """
    Heurística sencilla: cuenta palabras-tip en español vs inglés.
    Devuelve 'es-LA', 'en' u 'other'. Sirve para detectar el modo de falla en
    que el modelo responde en un idioma distinto al esperado.

    Filtra contenido XML antes de tokenizar para no inflar el conteo con
    nombres de tags del schema (technical_analysis, criterios_evaluados, ...).
    """
    if not text:
        return "other"
    # Quita todo lo que esté dentro de <...> y los nombres de tags
    cleaned = re.sub(r"<[^>]+>", " ", text)
    tokens = re.findall(r"[a-záéíóúñü]+", cleaned.lower())
    if not tokens:
        return "other"
    es_hits = sum(1 for t in tokens if t in _SPANISH_HINTS)
    en_hits = sum(1 for t in tokens if t in _ENGLISH_HINTS)
    if es_hits == 0 and en_hits == 0:
        return "other"
    if es_hits >= en_hits * 1.5:
        return "es-LA"
    if en_hits >= es_hits * 1.5:
        return "en"
    # Empate técnico: ambos idiomas tienen presencia significativa →
    # reportar "other" para no ocultar el modo de falla bilingüe (output
    # mezclado inglés/español).
    return "other"


# Frases tip de penalización doble. Conservador: detectamos si el modelo
# explícitamente menciona haber penalizado la misma falla más de una vez.
_DOUBLE_PENALTY_PATTERNS = [
    r"penaliz\w+\s+(?:doble|dos\s+veces|nuevamente|otra\s+vez)",
    r"se\s+(?:descuenta|resta)\s+(?:nuevamente|otra\s+vez|de\s+nuevo)",
    r"mismo\s+error\s+(?:en|se\s+penaliza|aplicado)",
]


def detect_double_penalty(text: str) -> bool:
    if not text:
        return False
    low = text.lower()
    return any(re.search(p, low) for p in _DOUBLE_PENALTY_PATTERNS)


# Schema válido = se respetó el formato XML del prompt (Reporte + propuesta_calificacion).
def detect_schema_valid(text: str) -> bool:
    if not text:
        return False
    has_report = bool(re.search(r"<\s*reporte\s*>",          text, re.IGNORECASE))
    has_propos = bool(re.search(r"<\s*propuesta_calificacion\s*>", text, re.IGNORECASE))
    return has_report and has_propos


# Formato 1: "C1: Bueno", "C2-1: Excelente", "C1 : 80" (lo del prompt _nuevo)
_CRITERION_LINE = re.compile(
    r"\b(C\d+(?:[-_.]\d+)?)\s*:\s*"
    r"(Excelente|Bueno|Suficiente|Debe\s+mejorar|No\s+aplica|\d+(?:[.,]\d+)?)",
    re.IGNORECASE | re.UNICODE,
)
# Formato 2 (XML anidado): "<C1>Bueno</C1>", "<C2-1>Excelente</C2-1>".
# Modelos como Gemini 3 a veces interpretan que el output schema XML aplica
# tambien a los criterios (no solo a las 4 tags principales) y devuelven
# este formato en vez del "C1: Bueno". Toleramos ambos.
_CRITERION_XML_TAG = re.compile(
    r"<(C\d+(?:[-_.]\d+)?)\s*>"
    r"\s*(Excelente|Bueno|Suficiente|Debe\s+mejorar|No\s+aplica|\d+(?:[.,]\d+)?)\s*"
    r"</\s*\1\s*>",
    re.IGNORECASE | re.UNICODE | re.DOTALL,
)
_CRITERIOS_BLOCK = re.compile(
    r"<criterios_evaluados>(.*?)</criterios_evaluados>",
    re.IGNORECASE | re.DOTALL,
)


def _normalize_criterion_keys(scores: Dict[str, str]) -> Dict[str, str]:
    """
    Normaliza IDs de criterio eliminando el sufijo de pregunta (ej. C1-1 -> C1)
    SOLO si la operación no produce colisiones.

    Contexto: el prompt permite al modelo emitir IDs en formato C{criterio}-{pregunta}
    (ej. C1-1 = criterio 1 de la pregunta 1). En tests con una única pregunta
    el sufijo es redundante y diferentes corridas del mismo modelo lo emiten
    inconsistentemente (C1, C1-1, C1-2 o incluso C1-1, C2-2, C8-8 por hallu-
    cinación de paridad). La normalización colapsa las variantes a la raíz.

    Si hubiera dos criterios con misma raíz (ej. C1-1 y C1-2 simultáneos en
    un test multi-pregunta real), se devuelve el dict original sin tocar para
    no perder información.
    """
    if not scores:
        return scores
    normalized: Dict[str, str] = {}
    for cid, val in scores.items():
        root = re.split(r"[-_.]", cid, maxsplit=1)[0].upper()
        if root in normalized:
            # Colision real: hay multiple "C1-X" -> mantener originales todos
            return scores
        normalized[root] = val
    return normalized


def extract_scores_by_criterion(text: str) -> Dict[str, str]:
    """
    Extrae un dict {criterio_id: nivel_o_puntaje} del bloque
    <criterios_evaluados>. Si el bloque no existe, busca en todo el texto.
    Tolera dos formatos de salida del LLM:
      1. "C1: Bueno"            (formato del prompt original)
      2. "<C1>Bueno</C1>"       (formato XML anidado, comun en Gemini 3)
    Los IDs se normalizan eliminando sufijo de pregunta (C1-1 -> C1) cuando
    no hay colisiones — ver `_normalize_criterion_keys`.
    Devuelve dict vacío si no encuentra nada.
    """
    if not text:
        return {}
    m = _CRITERIOS_BLOCK.search(text)
    scope = m.group(1) if m else text
    out: Dict[str, str] = {}
    # Formato XML primero (mas estricto, evita matches espurios)
    for cm in _CRITERION_XML_TAG.finditer(scope):
        cid = cm.group(1).upper()
        val = cm.group(2).strip()
        out[cid] = val
    # Si no encontró nada en formato XML, probar el formato "C1: Bueno"
    if not out:
        for cm in _CRITERION_LINE.finditer(scope):
            cid = cm.group(1).upper()
            val = cm.group(2).strip()
            out[cid] = val
    return _normalize_criterion_keys(out)


# =============================================================================
# Modelo Pydantic con el schema mínimo
# =============================================================================
class ExperimentLogEntry(BaseModel):
    """Una línea del log de experimentos: campos clave del experimento
    + extensiones para indicadores avanzados (intercorrida, per-criterio,
    Bland-Altman, eficiencia)."""
    model_config = ConfigDict(extra="allow")  # tolera extras sin romper

    experiment_id: str
    timestamp: str
    model: Optional[str] = None
    temperature: Optional[float] = None
    prompt_version: Optional[str] = None
    prompt_hash: Optional[str] = None           # sha256 corto del cuerpo del prompt
    scenario: Optional[str] = None              # "A" | "B" | "C"
    rubric_included: Optional[bool] = None
    pauta_included: Optional[bool] = None
    images_attached: int = 0
    reasoning_enabled: Optional[bool] = None
    max_tokens: Optional[int] = None

    transcription_id: Optional[str] = None
    student_id: Optional[str] = None            # sufijo numérico (001, 022, ...) para merge
    asignatura: Optional[str] = None
    tipo_evaluacion: Optional[str] = None

    repetition_idx: int = 0                     # 0-based; cuenta réplicas de la misma config

    tokens_input: Optional[int] = None
    tokens_output: Optional[int] = None
    tokens_reasoning: Optional[int] = None
    tokens_cache_read: Optional[int] = None
    tokens_cache_creation: Optional[int] = None
    tokens_total: Optional[int] = None          # input + output (output ya incluye reasoning)
    cost_input_usd: Optional[float] = None
    cost_output_usd: Optional[float] = None
    cost_reasoning_usd: Optional[float] = None
    cost_cache_read_usd: Optional[float] = None
    cost_cache_write_usd: Optional[float] = None
    cost_total_usd: Optional[float] = None
    pricing_known: Optional[bool] = None
    pricing_verified_at: Optional[str] = None
    duration_seconds: Optional[float] = None
    tokens_per_second: Optional[float] = None   # output_tokens / duration; throughput

    schema_valid: Optional[bool] = None
    parser_fallback_used: Optional[bool] = None
    output_language: Optional[str] = None
    double_penalty_detected: Optional[bool] = None

    parsed_score_total: Optional[float] = None
    scores_by_criterion: Dict[str, Any] = Field(default_factory=dict)
    scores_by_criterion_numeric: Dict[str, Any] = Field(default_factory=dict)
    n_criteria_assessed: int = 0

    ground_truth_prof_total: Optional[float] = None
    ground_truth_ayud_total: Optional[float] = None
    ground_truth_prof_by_criterion: Dict[str, Any] = Field(default_factory=dict)
    ground_truth_ayud_by_criterion: Dict[str, Any] = Field(default_factory=dict)
    delta_prof: Optional[float] = None
    delta_ayud: Optional[float] = None
    delta_by_criterion_prof: Dict[str, Any] = Field(default_factory=dict)
    delta_by_criterion_ayud: Dict[str, Any] = Field(default_factory=dict)

    raw_output_path: Optional[str] = None


# =============================================================================
# Constructor de entrada a partir de un Transcription de análisis
# =============================================================================
def build_log_entry(
    *,
    analysis_record: Transcription,
    experiment_id: str,
    raw_output_path: Optional[Union[str, Path]] = None,
    extra_fields: Optional[Dict[str, Any]] = None,
    score_extractor: Optional[TotalScoreExtractor] = None,
) -> ExperimentLogEntry:
    """
    Construye una ExperimentLogEntry a partir de un Transcription de análisis
    técnico ya generado. Los campos no derivables se reciben en `extra_fields`.

    Campos automáticos:
      - timestamp, model, temperature, max_tokens, reasoning_enabled
      - tokens_input/output, duration_seconds, cost_*_usd
      - parsed_score_total, scores_by_criterion
      - schema_valid, output_language, double_penalty_detected
      - prompt_version (= título del prompt)
      - raw_output_path (si se proporciona)

    Campos esperados en `extra_fields` (si aplican):
      - scenario:               'A' | 'B' | 'C'
      - rubric_included:        bool
      - pauta_included:         bool
      - images_attached:        int
      - transcription_id:       str
      - asignatura:             str
      - tipo_evaluacion:        str
      - ground_truth_prof_total: float
      - ground_truth_ayud_total: float
      - parser_fallback_used:   bool
    """
    extra = dict(extra_fields or {})
    text = analysis_record.reviewed_text or analysis_record.raw_response or ""

    # Tokens y latencia
    usage = (analysis_record.metadata or {}).get("usage", {}) or {}
    tin   = int(usage.get("input_tokens", 0) or 0)
    tout  = int(usage.get("output_tokens", 0) or 0)
    treas = int(usage.get("reasoning_tokens", 0) or 0)
    tcr   = int(usage.get("cache_read_tokens", 0) or 0)
    tcw   = int(usage.get("cache_creation_tokens", 0) or 0)
    latency_ms = int(usage.get("latency_ms", 0) or 0)

    model_id = (
        analysis_record.llm_config.model_id
        if analysis_record.llm_config else None
    )

    # Si la strategy ya calculó el costo (post 2026-04-29 esto es lo normal),
    # lo reutilizamos. Si no (records viejos), recalculamos con compute_cost.
    if "cost_total_usd" in usage and usage.get("cost_total_usd") is not None:
        ci  = usage.get("cost_input_usd")
        co  = usage.get("cost_output_usd")
        cre = usage.get("cost_reasoning_usd")
        crd = usage.get("cost_cache_read_usd")
        cwr = usage.get("cost_cache_write_usd")
        ctot = usage.get("cost_total_usd")
        pricing_known = bool(usage.get("pricing_known", True))
        verified_at   = usage.get("pricing_verified_at") or PRICING_VERIFIED_AT
    else:
        bd = compute_cost(
            model_id or "",
            input_tokens=tin,
            output_tokens=tout,
            reasoning_tokens=treas,
            cache_read_tokens=tcr,
            cache_creation_tokens=tcw,
        )
        ci, co, cre = bd["cost_input_usd"], bd["cost_output_usd"], bd["cost_reasoning_usd"]
        crd, cwr, ctot = bd["cost_cache_read_usd"], bd["cost_cache_write_usd"], bd["cost_total_usd"]
        pricing_known = bd["pricing_known"]
        verified_at   = bd["verified_at"]

    # Puntaje extraído + criterios
    extractor = score_extractor or TotalScoreExtractor(scale=(0.0, 100.0))
    parsed_total = extractor.extract(text)
    by_crit = extract_scores_by_criterion(text)
    by_crit_num = scores_to_numeric(by_crit)
    n_assessed = sum(1 for v in by_crit_num.values() if v is not None)

    # Heurísticas
    schema_ok   = detect_schema_valid(text)
    lang        = detect_output_language(text)
    double_pen  = detect_double_penalty(text)

    # Ground truth (totales)
    gt_prof = extra.get("ground_truth_prof_total")
    gt_ayud = extra.get("ground_truth_ayud_total")
    delta_prof = (parsed_total - gt_prof) if (parsed_total is not None and gt_prof is not None) else None
    delta_ayud = (parsed_total - gt_ayud) if (parsed_total is not None and gt_ayud is not None) else None

    # Ground truth por criterio + deltas
    gt_prof_crit = dict(extra.get("ground_truth_prof_by_criterion") or {})
    gt_ayud_crit = dict(extra.get("ground_truth_ayud_by_criterion") or {})
    delta_prof_crit: Dict[str, Optional[float]] = {}
    delta_ayud_crit: Dict[str, Optional[float]] = {}
    for cid, llm_val in by_crit_num.items():
        if llm_val is None:
            continue
        gp = gt_prof_crit.get(cid)
        if gp is not None:
            try:
                delta_prof_crit[cid] = float(llm_val) - float(gp)
            except (TypeError, ValueError):
                pass
        ga = gt_ayud_crit.get(cid)
        if ga is not None:
            try:
                delta_ayud_crit[cid] = float(llm_val) - float(ga)
            except (TypeError, ValueError):
                pass

    # Tokens consolidados + throughput.
    # NOTA: output_tokens ya incluye los reasoning/thinking tokens (así lo
    # reportan los wrappers de LangChain para Gemini/OpenAI/Anthropic), por lo
    # que NO se suma treas aparte (sería doble conteo). Ver src/pricing.py.
    total_tokens = (tin or 0) + (tout or 0)
    duration_s = round(latency_ms / 1000.0, 4) if latency_ms else None
    tps = (tout / duration_s) if (duration_s and duration_s > 0 and tout) else None

    # Hash del prompt — facilita reproducibilidad y detección de drift
    prompt_body = ""
    if analysis_record.prompt is not None:
        prompt_body = (
            getattr(analysis_record.prompt, "content", None)
            or getattr(analysis_record.prompt, "body", None)
            or getattr(analysis_record.prompt, "text", None)
            or ""
        )
    p_hash = hash_text(prompt_body) if prompt_body else None

    # Identificadores derivados
    transcription_id = extra.get("transcription_id")
    student_id = extra.get("student_id") or extract_student_id(transcription_id)
    repetition_idx = int(extra.get("repetition_idx", 0) or 0)

    return ExperimentLogEntry(
        experiment_id=experiment_id,
        timestamp=datetime.now(timezone.utc).isoformat(),
        model=model_id,
        temperature=analysis_record.temperature,
        prompt_version=(analysis_record.prompt.title if analysis_record.prompt else None),
        prompt_hash=p_hash,
        scenario=extra.get("scenario"),
        rubric_included=extra.get("rubric_included"),
        pauta_included=extra.get("pauta_included"),
        images_attached=int(extra.get("images_attached", 0) or 0),
        reasoning_enabled=bool((analysis_record.metadata or {}).get("reasoning_effort")) or None,
        max_tokens=analysis_record.max_tokens,

        transcription_id=transcription_id,
        student_id=student_id,
        asignatura=extra.get("asignatura"),
        tipo_evaluacion=extra.get("tipo_evaluacion"),
        repetition_idx=repetition_idx,

        tokens_input=tin,
        tokens_output=tout,
        tokens_reasoning=treas,
        tokens_cache_read=tcr,
        tokens_cache_creation=tcw,
        tokens_total=total_tokens,
        cost_input_usd=ci,
        cost_output_usd=co,
        cost_reasoning_usd=cre,
        cost_cache_read_usd=crd,
        cost_cache_write_usd=cwr,
        cost_total_usd=ctot,
        pricing_known=pricing_known,
        pricing_verified_at=verified_at,
        duration_seconds=duration_s,
        tokens_per_second=tps,

        schema_valid=schema_ok,
        parser_fallback_used=extra.get("parser_fallback_used"),
        output_language=lang,
        double_penalty_detected=double_pen,

        parsed_score_total=parsed_total,
        scores_by_criterion=by_crit,
        scores_by_criterion_numeric=by_crit_num,
        n_criteria_assessed=n_assessed,

        ground_truth_prof_total=gt_prof,
        ground_truth_ayud_total=gt_ayud,
        ground_truth_prof_by_criterion=gt_prof_crit,
        ground_truth_ayud_by_criterion=gt_ayud_crit,
        delta_prof=delta_prof,
        delta_ayud=delta_ayud,
        delta_by_criterion_prof=delta_prof_crit,
        delta_by_criterion_ayud=delta_ayud_crit,

        raw_output_path=str(raw_output_path) if raw_output_path else None,
    )


# =============================================================================
# Logger — escribe el JSONL append-only
# =============================================================================
class ExperimentLogger:
    """
    Append-only JSONL en `<run_root>/experiment_log.jsonl`. Pensado para vivir
    junto a `index.jsonl` y `manifest.json` que ya escribe `RunStore`.

    Uso típico:
        with ExperimentLogger(run_root) as log:
            log.append(entry)
    """

    FILENAME = "experiment_log.jsonl"

    def __init__(self, run_root: Union[str, Path]):
        self.root = Path(run_root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / self.FILENAME

    def __enter__(self) -> "ExperimentLogger":
        return self

    def __exit__(self, *exc) -> None:
        return None

    def append(self, entry: ExperimentLogEntry) -> Path:
        # Auto-completar repetition_idx si quedó en 0 (default) — cuenta cuántas
        # corridas previas comparten misma config. Permite groupby en notebook
        # sin tener que recalcular cumcount manualmente.
        if entry.repetition_idx == 0:
            entry.repetition_idx = compute_repetition_idx(
                self.path,
                transcription_id=entry.transcription_id,
                model=entry.model,
                scenario=entry.scenario,
                prompt_version=entry.prompt_version,
                temperature=entry.temperature,
            )
        line = json.dumps(entry.model_dump(mode="json"), ensure_ascii=False)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        return self.path


__all__ = [
    "ExperimentLogEntry",
    "ExperimentLogger",
    "build_log_entry",
    "estimate_cost_usd",
    "detect_output_language",
    "detect_double_penalty",
    "detect_schema_valid",
    "extract_scores_by_criterion",
    "scores_to_numeric",
    "level_to_score",
    "extract_student_id",
    "hash_text",
    "compute_repetition_idx",
    "DEFAULT_RUBRIC_LEVEL_MAP",
    "PRICING_USD_PER_MTOK",
    "PRICING_VERIFIED_AT",
    "MODEL_PRICING",
]
