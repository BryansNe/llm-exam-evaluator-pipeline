"""
Orquestación de alto nivel del pipeline transcripción → análisis técnico.

Este módulo NO existía en el repo original (la orquestación estaba dispersa
entre los endpoints HTTP y los services). Aquí se expone como una API
Python plana, alineada con el objetivo de evaluaLLM-core: experimentar
con prompts, modelos y temperaturas desde scripts.

NOTA: bloque de feedback no usado en esta versión — la generación de
retroalimentación al estudiante (etapa 3 del pipeline original) está
deshabilitada por requerimiento del proyecto.
"""
from __future__ import annotations
from src.strategies.transcription.mock_strategy import MockTranscriptionStrategy
from pathlib import Path
from typing import List, Optional, Union

from .models import LLMModel, Prompt, Transcription
from .services.analysis_service import generate_analysis
from .services.transcription_service import create_transcription
from .strategies.transcription import (
    LangChainTranscriptionStrategy,
    MockTranscriptionStrategy,
    TranscriptionStrategy,
)


def transcribe(
    files: List[Union[str, Path]],
    *,
    llm_model: LLMModel,
    prompt: Prompt,
    temperature: float = 1.0,
    max_tokens: int = 10000,
    enable_thinking: bool = False,
    reasoning_effort: Optional[str] = None,
    api_key: Optional[str] = None,
    use_mock: bool = False,
    **academic_context,
) -> Transcription:
    """
    Etapa 1: TRANSCRIPCIÓN.
    Toma archivos (PDF/imagen/texto) y devuelve un Transcription
    con record_type=TRANSCRIPTION.
    """
    strategy: TranscriptionStrategy = (
        MockTranscriptionStrategy() if use_mock else LangChainTranscriptionStrategy()
    )

    return create_transcription(
        files=files,
        llm_model=llm_model,
        prompt=prompt,
        strategy=strategy,
        temperature=temperature,
        max_tokens=max_tokens,
        enable_thinking=enable_thinking,
        reasoning_effort=reasoning_effort,
        api_key=api_key,
        **academic_context,
    )


def analyze(
    *,
    llm_model: LLMModel,
    base_prompt: Prompt,
    target_text: Optional[str] = None,
    source_record: Optional[Transcription] = None,
    rubric: Optional[Union[str, Path]] = None,
    guidelines: Optional[Union[str, Path]] = None,
    images: Optional[List[Union[str, Path]]] = None,
    temperature: float = 1.0,
    max_tokens: int = 4000,
    enable_thinking: bool = False,
    reasoning_effort: str = "",
    api_key: Optional[str] = None,
) -> Transcription:
    """
    Etapa 2: ANÁLISIS TÉCNICO.
    Toma un texto (manual o desde un Transcription) + rúbrica + pauta y
    devuelve un Transcription con record_type=TECHNICAL_ANALYSIS.

    Si se proveen `images`, se adjuntan al input del LLM como bloques
    multimodales (Escenarios A y C).
    """
    return generate_analysis(
        llm_model=llm_model,
        base_prompt=base_prompt,
        target_text=target_text,
        source_record=source_record,
        rubric=rubric,
        guidelines=guidelines,
        images=images,
        temperature=temperature,
        max_tokens=max_tokens,
        enable_thinking=enable_thinking,
        reasoning_effort=reasoning_effort,
        api_key=api_key,
    )


def transcribe_and_analyze(
    files: List[Union[str, Path]],
    *,
    transcription_llm: LLMModel,
    transcription_prompt: Prompt,
    analysis_llm: LLMModel,
    analysis_prompt: Prompt,
    rubric: Optional[Union[str, Path]] = None,
    guidelines: Optional[Union[str, Path]] = None,
    transcription_temperature: float = 1.0,
    analysis_temperature: float = 1.0,
    api_key: Optional[str] = None,
    use_mock_transcription: bool = False,
    **academic_context,
) -> tuple[Transcription, Transcription]:
    """
    Pipeline completo en un solo llamado: transcribe → analiza.
    Devuelve (transcripción, análisis_técnico).
    """
    transcription = transcribe(
        files=files,
        llm_model=transcription_llm,
        prompt=transcription_prompt,
        temperature=transcription_temperature,
        api_key=api_key,
        use_mock=use_mock_transcription,
        **academic_context,
    )

    analysis = analyze(
        llm_model=analysis_llm,
        base_prompt=analysis_prompt,
        source_record=transcription,
        rubric=rubric,
        guidelines=guidelines,
        temperature=analysis_temperature,
        api_key=api_key,
    )

    return transcription, analysis
