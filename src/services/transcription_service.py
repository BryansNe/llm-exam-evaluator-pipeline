"""
Origen: transcriptions/services/transcription_service.py
Cambios:
  - se elimina la dependencia de Django ORM (Transcription.objects.create,
    get_object_or_404, default_storage, settings.MEDIA_ROOT).
  - los registros se construyen como objetos Pydantic (src.models.Transcription)
    en memoria. La persistencia (sqlite, json, parquet, etc.) se delega al
    consumidor en una capa superior — esta versión core NO impone backend.
  - los archivos de entrada se reciben como List[Path] (no UploadedFile).
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, List, Optional, Union
from src.strategies.transcription.mock_strategy import MockTranscriptionStrategy
from langchain_core.language_models.chat_models import BaseChatModel

from ..models import (
    LLMModel,
    Prompt,
    RecordType,
    Status,
    Transcription,
)
from ..llm_factory import create_llm
from ..strategies.transcription import (
    TranscriptionStrategy,
    PromptContext,
    TranscriptionResult,
)


def _build_prompt_context(prompt: Prompt) -> PromptContext:
    """Convierte el modelo Prompt en el PromptContext que consume la strategy."""
    return PromptContext(
        title=prompt.title,
        description=prompt.description or "",
        background=prompt.background,
        context=prompt.context,
        instructions=prompt.instructions,
        output_instructions=prompt.output_instructions,
        output_examples=prompt.output_examples,
        inputs=prompt.inputs,
        outputs=prompt.outputs,
        output_format=(
            prompt.output_format.value
            if hasattr(prompt.output_format, "value")
            else str(prompt.output_format)
        ),
    )


def create_transcription(
    files: List[Union[str, Path]],
    llm_model: LLMModel,
    prompt: Prompt,
    strategy: TranscriptionStrategy,
    *,
    temperature: float = 1.0,
    max_tokens: int = 10000,
    enable_thinking: bool = False,
    reasoning_effort: Optional[str] = None,
    api_key: Optional[str] = None,
    user_email: Optional[str] = None,
    assignment_code: str = "",
    assignment=None,
    student_id: str = "",
    evaluation_type: str = "",
    evaluation_num: int = 1,
    period: str = "",
    year: int = 2025,
) -> Transcription:
    """
    Crea un registro Transcription procesando los archivos con la estrategia indicada.

    Equivalente al `create_transcription` original, sin Django ni almacenamiento
    automático en disco/DB. El registro devuelto puede luego serializarse o
    persistirse según convenga al experimento.
    """
    file_paths = [Path(f) for f in files]

    transcription = Transcription(
        created_by_email=user_email,
        llm_config=llm_model,
        prompt=prompt,
        temperature=temperature,
        max_tokens=max_tokens,
        record_type=RecordType.TRANSCRIPTION,
        source_files=[{"name": p.name, "path": str(p)} for p in file_paths],
        status=Status.PROCESSING,
        assignment=assignment,
        assignment_code=assignment_code,
        student_id=student_id,
        evaluation_type=evaluation_type,
        evaluation_num=evaluation_num,
        period=period,
        year=year,
        metadata={
            "type": RecordType.TRANSCRIPTION.value,
            "enable_thinking": enable_thinking,
            "reasoning_effort": reasoning_effort,
        },
    )

    prompt_context = _build_prompt_context(prompt)

    try:
        if isinstance(strategy, MockTranscriptionStrategy):
            chat_model = None
        else:
            chat_model = create_llm(
                llm_model=llm_model,
                temperature=temperature,
                max_tokens=max_tokens,
                enable_thinking=enable_thinking,
                reasoning_effort=reasoning_effort,
                api_key=api_key,
            )

        result: TranscriptionResult = strategy.generate_transcript(
            files=file_paths,
            llm=chat_model,
            prompt_context=prompt_context,
            temperature=temperature,
            max_tokens=max_tokens,
        )

        if result.success:
            transcription.raw_response = result.transcription
            transcription.reviewed_text = result.transcription
            transcription.status = Status.DRAFT
            transcription.metadata.update({
                "usage": result.usage.model_dump(),
                "strategy": strategy.get_strategy_name(),
                "output_format": prompt_context.output_format,
                "extracted_outputs": result.extracted_outputs or None,
            })
        else:
            transcription.status = Status.FAILED
            transcription.metadata.update({
                "usage": result.usage.model_dump(),
                "strategy": strategy.get_strategy_name(),
                "error": result.error_message,
            })

    except Exception as e:
        transcription.status = Status.FAILED
        transcription.metadata["error"] = str(e)
        print(f"Error processing transcription: {e}")

    transcription.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    return transcription


def save_review(transcription: Transcription, text: str) -> Transcription:
    """
    Marca la transcripción como COMPLETED con el texto revisado.
    Equivalente puro al endpoint /save/ del proyecto original.
    """
    transcription.reviewed_text = text
    transcription.status = Status.COMPLETED
    transcription.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    return transcription
