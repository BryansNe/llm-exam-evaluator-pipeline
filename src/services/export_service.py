"""
Origen: transcriptions/services/export_service.py
Cambios:
  - acepta Iterable[Transcription] en vez de un Django QuerySet.
  - se eliminan accesos a `record.get_status_display()`/`get_evaluation_type_display()`/
    `get_period_display()` (eran helpers Django generados por choices).
    Se reemplazan por funciones de display equivalentes.
  - se elimina la dependencia de `select_related`.
"""
import io
from typing import Iterable, Literal

import pandas as pd

from ..models import (
    EvaluationType,
    Period,
    RecordType,
    Status,
    Transcription,
)
from ..record_utils import resolve_record_type


_STATUS_DISPLAY = {
    Status.PENDING.value: "Pendiente",
    Status.PROCESSING.value: "Procesando",
    Status.COMPLETED.value: "Completado",
    Status.FAILED.value: "Fallido",
    Status.DRAFT.value: "Borrador",
}

_EVALUATION_TYPE_DISPLAY = {
    EvaluationType.CERTAMEN.value: "Certamen",
    EvaluationType.TEST.value: "Test",
    EvaluationType.RECUPERATIVO.value: "Recuperativo",
    EvaluationType.OTRO.value: "Otro",
}

_PERIOD_DISPLAY = {
    Period.SEM_1.value: "Semestre 1",
    Period.SEM_2.value: "Semestre 2",
    Period.SEM.value: "Semestral",
    Period.TRIM_1.value: "Trimestre 1",
    Period.TRIM_2.value: "Trimestre 2",
    Period.TRIM_3.value: "Trimestre 3",
    Period.OTRO.value: "Otro",
}

_PROMPT_TYPE_DISPLAY = {
    "transcription": "Transcripción",
    "technical_analysis": "Análisis Técnico",
    "feedback": "Retroalimentación",
    "other": "Otro",
}


def _status_display(value) -> str:
    v = value.value if hasattr(value, "value") else str(value)
    return _STATUS_DISPLAY.get(v, v)


def _evaluation_type_display(value: str) -> str:
    return _EVALUATION_TYPE_DISPLAY.get(value or "", "")


def _period_display(value: str) -> str:
    return _PERIOD_DISPLAY.get(value or "", "")


def _prompt_type_display(value) -> str:
    v = value.value if hasattr(value, "value") else str(value or "")
    return _PROMPT_TYPE_DISPLAY.get(v, v)


def generate_records_export(
    records: Iterable[Transcription],
    fmt: Literal['xlsx', 'csv'] = 'xlsx',
) -> bytes:
    """
    Generates an export file (XLSX or CSV) for the given iterable of Transcription records.
    """

    data = []
    for record in records:
        meta = record.metadata or {}
        usage = meta.get('usage', {}) if isinstance(meta.get('usage', {}), dict) else {}
        record_type = resolve_record_type(record)

        # Resolve title
        parts = []
        if record.year:
            parts.append(str(record.year))
        if record.period:
            parts.append(record.period)
        if record.assignment_code:
            parts.append(record.assignment_code)
        if record.student_id:
            parts.append(f"estud:{record.student_id}")

        if parts:
            academic_title = "-".join(parts)
            if record_type == RecordType.TECHNICAL_ANALYSIS.value:
                title = f"analysis:{academic_title}"
            elif record_type == RecordType.FEEDBACK.value:
                title = f"feedback:{academic_title}"
            else:
                title = academic_title
        else:
            title = meta.get('title') or f"Registro #{record.id}"

        # Resolve source files as comma-separated names
        source_files_list = record.source_files or []
        source_file_names = ", ".join(
            f.get('name', str(f)) if isinstance(f, dict) else str(f)
            for f in source_files_list
        ) if source_files_list else ""

        data.append({
            # — Identification —
            "ID": record.id,
            "Título": title,
            "Tipo": record_type,
            "Estado": _status_display(record.status),

            # — Academic Context —
            "Asignatura (Código)": record.assignment_code or "",
            "Asignatura (Clasificación)": record.assignment.display_name if record.assignment else "",
            "Estudiante": record.student_id or "",
            "Tipo Evaluación": _evaluation_type_display(record.evaluation_type),
            "N° Evaluación": record.evaluation_num,
            "Período": _period_display(record.period),
            "Año": record.year,

            # — User & Dates —
            "Usuario": record.created_by_email or "",
            "Fecha Creación": record.created_at.replace(tzinfo=None) if record.created_at else "",
            "Fecha Actualización": record.updated_at.replace(tzinfo=None) if record.updated_at else "",

            # — LLM Configuration —
            "Modelo LLM": str(record.llm_config) if record.llm_config else "",
            "Temperatura": record.temperature,
            "Max Tokens (Config)": record.max_tokens,
            "Prompt Usado": record.prompt.title if record.prompt else "",
            "Prompt Tipo": _prompt_type_display(record.prompt.type) if record.prompt else "",

            # — Token Usage —
            "Tokens Input": usage.get('input_tokens', usage.get('prompt_tokens', 0)),
            "Tokens Output": usage.get('output_tokens', usage.get('completion_tokens', 0)),
            "Tokens Reasoning": usage.get('reasoning_tokens', 0),
            "Tokens Total": usage.get('total_tokens', 0),
            "Latencia (ms)": usage.get('latency_ms', 0),
            "Esfuerzo Razonamiento": meta.get('reasoning_effort', ''),

            # — Source Files & References —
            "Archivos Fuente": source_file_names,
            "Rúbrica": meta.get('rubric', ''),
            "Registro Fuente ID": record.source_record_id or "",

            # — Content —
            "Respuesta Raw": record.raw_response,
            "Texto Revisado": record.reviewed_text,
        })

    df = pd.DataFrame(data)
    output = io.BytesIO()

    if fmt == 'xlsx':
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='Records')
        return output.getvalue()

    elif fmt == 'csv':
        df.to_csv(output, index=False, encoding='utf-8-sig')
        return output.getvalue()

    else:
        raise ValueError(f"Unsupported format: {fmt}")
