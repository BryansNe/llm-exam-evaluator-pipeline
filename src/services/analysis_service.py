"""
Origen: transcriptions/api/endpoints/analysis.py (función generate_analysis HTTP)

Esta es la EXTRACCIÓN de la orquestación CORE_LOGIC que en el repo original
estaba mezclada con el wrapper HTTP del endpoint POST /api/transcriptions/analysis/generate/.
La firma se cambió a una función Python pura (sin request, sin UploadedFile,
sin acreate de Django). Lógica intacta.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import List, Optional, Union

from ..models import (
    LLMModel,
    Prompt,
    RecordType,
    Status,
    Transcription,
)
from ..llm_factory import create_llm
from ..files import extract_text_from_file
from ..strategies.analysis.langchain import LangChainAnalysisStrategy
from ..strategies.analysis.schemas import AnalysisInputs, AnalysisResult


def _build_target_title(record: Transcription) -> str:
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
        return "-".join(parts)
    return (record.metadata or {}).get("title") or f"Registro #{record.id}"


def generate_analysis(
    *,
    llm_model: LLMModel,
    base_prompt: Prompt,
    target_text: Optional[str] = None,
    source_record: Optional[Transcription] = None,
    rubric: Optional[Union[str, Path]] = None,
    guidelines: Optional[Union[str, Path]] = None,
    images: Optional[List[Union[str, Path]]] = None,
    temperature: float = 1.0,
    max_tokens: int = 2000,
    enable_thinking: bool = False,
    reasoning_effort: str = "",
    api_key: Optional[str] = None,
    user_email: Optional[str] = None,
) -> Transcription:
    """
    Genera un análisis técnico basado en un texto objetivo + rúbrica + pauta.

    Inputs:
      - target_text         → string con el texto a analizar (transcripción).
        ó
      - source_record       → un Transcription previo del cual tomar
                              `reviewed_text or raw_response`.
      - rubric / guidelines → ruta a archivo (PDF/MD/TXT) o string crudo.
      - llm_model           → LLMModel a usar.
      - base_prompt         → Prompt de tipo TECHNICAL_ANALYSIS.

    Devuelve un Transcription con record_type=TECHNICAL_ANALYSIS y
    status=DRAFT (o FAILED si la generación falló). NO persiste nada;
    el consumidor decide cómo guardarlo.
    """
    # 1. Resolver target text
    target_source = "Manual Input"

    if source_record is not None:
        target_text = source_record.reviewed_text or source_record.raw_response
        target_source = f"Transcription #{source_record.id}"
    elif not target_text:
        raise ValueError("Either target_text or source_record must be provided.")

    if not target_text:
        raise ValueError("Target text is empty.")

    # 2. Parse rubric / guidelines (acepta path o string)
    rubric_text = ""
    rubric_filename = "None"
    if rubric is not None:
        if isinstance(rubric, (str, Path)) and Path(str(rubric)).exists():
            rubric_filename = Path(str(rubric)).name
            rubric_text = extract_text_from_file(rubric)
        else:
            rubric_text = str(rubric)
            rubric_filename = "rubric.txt"

    guidelines_text = ""
    guidelines_filename: Optional[str] = None
    if guidelines is not None:
        if isinstance(guidelines, (str, Path)) and Path(str(guidelines)).exists():
            guidelines_filename = Path(str(guidelines)).name
            guidelines_text = extract_text_from_file(guidelines)
        else:
            guidelines_text = str(guidelines)
            guidelines_filename = "guidelines.txt"

    # 3. Preparar inputs y LLM
    inputs = AnalysisInputs(
        target_text=target_text,
        rubric_text=rubric_text,
        guidelines_text=guidelines_text,
        rubric_filename=rubric_filename,
        guidelines_filename=guidelines_filename,
        target_source=target_source,
    )

    llm = create_llm(
        llm_model=llm_model,
        temperature=temperature,
        max_tokens=max_tokens,
        enable_thinking=enable_thinking,
        reasoning_effort=reasoning_effort or None,
        api_key=api_key,
    )

    # Resolver imágenes (opcional, Escenarios A y C)
    image_paths: List[Path] = []
    if images:
        for raw in images:
            p = Path(str(raw))
            if not p.exists():
                raise FileNotFoundError(f"Imagen no existe: {p}")
            image_paths.append(p)

    strategy = LangChainAnalysisStrategy()
    result: AnalysisResult = strategy.generate_analysis(
        inputs, llm, base_prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        images=image_paths or None,
    )

    if not result.success:
        raise RuntimeError(f"Analysis Generation Failed: {result.error_message}")

    # 4. Construir título del análisis
    if source_record is not None:
        parts = []
        if source_record.year:
            parts.append(str(source_record.year))
        if source_record.period:
            parts.append(source_record.period)
        if source_record.assignment_code:
            parts.append(source_record.assignment_code)
        if source_record.student_id:
            parts.append(f"estud:{source_record.student_id}")
        if parts:
            analysis_title = f"analysis:{'-'.join(parts)}"
        else:
            source_title = (source_record.metadata or {}).get(
                "title", f"Transcription #{source_record.id}"
            )
            analysis_title = f"análisis:{source_title}"
    else:
        analysis_title = f"analysis:manual-{datetime.now().strftime('%Y%m%d')}"

    # 5. Construir el registro Transcription resultante
    source_files = []
    if rubric_filename and rubric_filename != "None":
        source_files.append(rubric_filename)
    if guidelines_filename:
        source_files.append(guidelines_filename)
    for p in image_paths:
        source_files.append(p.name)

    return Transcription(
        created_by_email=user_email,
        llm_config=llm_model,
        prompt=base_prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        record_type=RecordType.TECHNICAL_ANALYSIS,
        source_record_id=source_record.id if source_record else None,
        source_files=source_files,
        raw_response=result.analysis_text,
        reviewed_text=result.analysis_text,
        status=Status.DRAFT,
        # Hereda contexto académico del registro fuente si existe
        assignment=source_record.assignment if source_record else None,
        assignment_code=source_record.assignment_code if source_record else "",
        student_id=source_record.student_id if source_record else "",
        evaluation_type=source_record.evaluation_type if source_record else "",
        evaluation_num=source_record.evaluation_num if source_record else 1,
        period=source_record.period if source_record else "",
        year=source_record.year if source_record else 2025,
        metadata={
            "target_source": target_source,
            "source_record_id": source_record.id if source_record else None,
            "usage": result.usage,
            "rubric": rubric_filename,
            "type": RecordType.TECHNICAL_ANALYSIS.value,
            "title": analysis_title,
            "reasoning_effort": reasoning_effort or None,
            "images_attached_paths": [str(p) for p in image_paths],
            "images_attached_count": len(image_paths),
        },
    )


# ---------------------------------------------------------------------------
# NOTA: bloque de feedback no usado en esta versión.
#
# El repo original definía además un `generate_feedback()` análogo a este
# `generate_analysis()` pero con record_type=FEEDBACK, dedicado a producir
# texto de retroalimentación al estudiante a partir del análisis técnico.
# Por requerimiento explícito del proyecto evaluaLLM-core, esa generación
# está deshabilitada en esta versión y por eso no se migró.
#
# Si en el futuro se reincorpora, debería vivir en este mismo módulo como
# una función `generate_feedback(...)` con la misma forma — recibe un
# `source_record` de tipo TECHNICAL_ANALYSIS y emite un Transcription
# con record_type=FEEDBACK.
# ---------------------------------------------------------------------------
