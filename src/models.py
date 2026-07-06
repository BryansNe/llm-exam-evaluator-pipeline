"""
Modelos de dominio (sin Django ORM).

Reemplazan estos modelos del repo original:
  - tasks/models.py            → LLMModel, Provider
  - prompts/models.py          → Prompt, PromptType, OutputFormat
  - transcriptions/models.py   → Assignment, Transcription, Status, RecordType, EvaluationType, Period

Se conservan exactamente los mismos campos y enumeraciones para preservar
la integridad de datos legacy. Las relaciones FK del ORM se modelan como
identificadores enteros (assignment_id, llm_config_id, prompt_id, source_record_id)
o como referencias por objeto cuando se construyen en memoria.

Nota: el valor 'feedback' del enum RecordType y del enum PromptType se conserva
únicamente para soportar registros históricos importados desde la BD legacy
(import_legacy_records). En esta versión no se generan registros NUEVOS
de tipo feedback (la generación de retroalimentación al estudiante está
deshabilitada por requerimiento del proyecto).
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


# =============================================================================
# tasks/models.py → LLMModel
# =============================================================================
class Provider(str, Enum):
    GOOGLE = "google"
    OPENAI = "openai"
    ANTHROPIC = "anthropic"


class LLMModel(BaseModel):
    """Configuración de un modelo LLM disponible."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: Optional[int] = None
    provider: Provider
    model_id: str = Field(..., description="Identificador del modelo en el API (e.g. 'gpt-4-turbo').")
    description: Optional[str] = None
    is_thinking_model: bool = False
    available_reasoning_efforts: List[str] = Field(default_factory=list)
    is_legacy: bool = False
    supports_images: bool = False
    supports_audio: bool = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    def __str__(self) -> str:
        return f"{self.provider.value} - {self.model_id}"


# =============================================================================
# prompts/models.py → Prompt
# =============================================================================
class PromptType(str, Enum):
    TRANSCRIPTION = "transcription"
    TECHNICAL_ANALYSIS = "technical_analysis"
    FEEDBACK = "feedback"  # Conservado por compatibilidad con prompts legacy importados.
    OTHER = "other"


class OutputFormat(str, Enum):
    XML = "xml"
    JSON = "json"


class Prompt(BaseModel):
    """
    Plantilla de prompt reutilizable. Mantiene la misma estructura del modelo
    Django original para que las strategies (LangChainAnalysisStrategy,
    LangChainTranscriptionStrategy) sigan funcionando sin modificar su lógica.
    """
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: Optional[int] = None
    title: str
    description: Optional[str] = None
    type: PromptType = PromptType.OTHER

    # Componentes principales del prompt (listas de strings)
    background: List[str] = Field(default_factory=list)
    context: List[str] = Field(default_factory=list)
    instructions: List[str] = Field(default_factory=list)

    # Configuración de salida
    output_format: OutputFormat = OutputFormat.XML
    output_instructions: List[str] = Field(default_factory=list)
    output_examples: List[Any] = Field(default_factory=list)

    # Definición de inputs y outputs esperados
    inputs: List[Dict[str, Any]] = Field(default_factory=list)
    outputs: List[Dict[str, Any]] = Field(default_factory=list)

    # Meta
    is_public: bool = False
    created_by_email: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    def __str__(self) -> str:
        return f"{self.title} ({'Public' if self.is_public else 'Private'})"


# =============================================================================
# transcriptions/models.py → Assignment, Transcription
# =============================================================================
class Assignment(BaseModel):
    """Clasificación de curso (e.g. 'Cálculo 1', 'Álgebra 1')."""
    id: Optional[int] = None
    name: str = Field(..., description="Slug, e.g. 'algebra-1'")
    display_name: str = Field(..., description="Nombre legible, e.g. 'Álgebra 1'")

    def __str__(self) -> str:
        return self.display_name


class Status(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    DRAFT = "draft"


class RecordType(str, Enum):
    TRANSCRIPTION = "transcription"
    TECHNICAL_ANALYSIS = "technical_analysis"
    # NOTA: 'feedback' se conserva en el enum únicamente para soportar registros
    # legacy importados. No se generan registros NUEVOS de feedback en esta versión.
    FEEDBACK = "feedback"


class EvaluationType(str, Enum):
    CERTAMEN = "certamen"
    TEST = "test"
    RECUPERATIVO = "recuperativo"
    OTRO = "otro"


class Period(str, Enum):
    SEM_1 = "sem_1"
    SEM_2 = "sem_2"
    SEM = "sem"
    TRIM_1 = "trim_1"
    TRIM_2 = "trim_2"
    TRIM_3 = "trim_3"
    OTRO = "otro"


class Transcription(BaseModel):
    """
    Registro unificado de transcripción / análisis técnico (record_type).
    Sin ORM: es un contenedor de datos que se serializa a JSON, parquet o
    SQLite directamente cuando se necesita persistir.
    """
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: Optional[int] = None

    # Contexto académico
    assignment: Optional[Assignment] = None
    assignment_code: str = ""
    student_id: str = ""
    evaluation_type: str = ""
    evaluation_num: int = 1
    period: str = ""
    year: int = 2025

    # Lineage
    created_by_email: Optional[str] = None
    source_record_id: Optional[int] = None

    # Configuración del run
    llm_config: Optional[LLMModel] = None
    prompt: Optional[Prompt] = None
    temperature: float = 0.7
    max_tokens: int = 2000

    # Contenido
    source_files: List[Any] = Field(default_factory=list)
    raw_response: str = ""
    reviewed_text: str = ""

    # Estado
    status: Status = Status.PENDING
    record_type: RecordType
    metadata: Dict[str, Any] = Field(default_factory=dict)

    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @classmethod
    def normalize_record_type(cls, value: Any) -> str:
        valid = {item.value for item in RecordType}
        if value not in valid:
            raise ValueError(f"Invalid record_type: {value!r}")
        return value

    def get_record_type_value(self) -> str:
        if isinstance(self.record_type, RecordType):
            return self.record_type.value
        return self.normalize_record_type(self.record_type)

    def validate_lineage(self) -> None:
        """
        Equivalente a Transcription.clean() del modelo original.
        Verifica las restricciones de linaje source_record ↔ record_type.
        """
        record_type = self.get_record_type_value()

        if self.source_record_id is None:
            return

        if record_type == RecordType.TRANSCRIPTION.value:
            raise ValueError("Transcription records cannot have a source_record.")

        # Las verificaciones cruzadas con el tipo del source requieren el
        # registro fuente; quien orqueste debe pasar esa información.

    def __str__(self) -> str:
        owner = self.created_by_email or "anon"
        return f"Transcription #{self.id} by {owner}"


__all__ = [
    "Provider",
    "LLMModel",
    "PromptType",
    "OutputFormat",
    "Prompt",
    "Assignment",
    "Status",
    "RecordType",
    "EvaluationType",
    "Period",
    "Transcription",
]
