"""
Origen: utils/strategies/transcription/schemas.py
Cambios: import relativo del response_parser.
"""
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field
from pathlib import Path


class PromptContext(BaseModel):
    """
    Contains all prompt-related information needed for transcription.
    Built from the Prompt model data.
    """
    title: str
    description: str = ""
    background: List[str] = Field(default_factory=list)
    context: List[str] = Field(default_factory=list)
    instructions: List[str] = Field(default_factory=list)
    output_instructions: List[str] = Field(default_factory=list)
    output_examples: List[str] = Field(default_factory=list)
    inputs: List[Dict[str, Any]] = Field(default_factory=list)
    outputs: List[Dict[str, Any]] = Field(default_factory=list)
    output_format: str = "xml"

    def to_prompt_text(self, file_contents: Optional[Dict[str, str]] = None) -> str:
        """
        Converts the context into a formatted prompt string.
        Uses the appropriate ResponseParser for the output schema section.
        """
        from .response_parser import ResponseParserFactory

        parts = []

        if self.background:
            parts.append("<background>\n" + "\n".join(f"- {b}" for b in self.background) + "\n</background>")

        if self.context:
            parts.append("<context>\n" + "\n".join(f"- {c}" for c in self.context) + "\n</context>")

        if self.instructions:
            parts.append("<instructions>\n" + "\n".join(f"- {i}" for i in self.instructions) + "\n</instructions>")

        if file_contents:
            parts.append("<inputs>")
            for i, (fname, content) in enumerate(file_contents.items(), 1):
                parts.append(f"<input_{i}>\n{content}\n</input_{i}>")
            parts.append("</inputs>")

        if self.output_instructions:
            parts.append("<output_instructions>\n" + "\n".join(f"- {o}" for o in self.output_instructions) + "\n</output_instructions>")

        # Delegate schema section to the appropriate parser
        if self.outputs:
            parser = ResponseParserFactory.get(self.output_format)
            parts.append(parser.build_schema_instructions(self.outputs))

        if self.output_examples:
            parts.append("<output_examples>\n" + "\n".join(f"- {e}" for e in self.output_examples) + "\n</output_examples>")

        return "\n\n".join(parts)


class UsageData(BaseModel):
    """
    Standardized token usage and cost information from the LLM call.
    Field names are provider-agnostic.

    Cambio 2026-04-29: se agregan campos de prompt-caching (`cache_read_tokens`,
    `cache_creation_tokens`) y un desglose de costo USD calculado con
    `src.pricing.compute_cost`. `cost_usd` se mantiene por retrocompatibilidad
    y queda igual a `cost_total_usd`.
    """
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    reasoning_tokens: int = 0
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0
    model: str = ""
    latency_ms: int = 0

    # --- Costo desglosado (USD) ---
    cost_input_usd: Optional[float] = None
    cost_output_usd: Optional[float] = None
    cost_reasoning_usd: Optional[float] = None
    cost_cache_read_usd: Optional[float] = None
    cost_cache_write_usd: Optional[float] = None
    cost_total_usd: Optional[float] = None
    cost_usd: float = 0.0  # legacy alias = cost_total_usd (0.0 si modelo desconocido)
    pricing_known: bool = False
    pricing_verified_at: Optional[str] = None

    # Metadata crudo de uso del proveedor (para auditoría / recálculo de costo).
    # En transcripción puede haber varios intentos → se guarda la lista por llamada.
    raw_usage: Optional[Dict[str, Any]] = None

    extra: Dict[str, Any] = Field(default_factory=dict)


class TranscriptionResult(BaseModel):
    """
    Result returned by a transcription strategy.
    Contains the generated text and usage metadata.
    """
    transcription: str
    extracted_outputs: Dict[str, Any] = Field(default_factory=dict)
    usage: UsageData = Field(default_factory=UsageData)
    success: bool = True
    error_message: Optional[str] = None

    @classmethod
    def from_error(cls, error: str) -> "TranscriptionResult":
        """Factory method for creating a failed result."""
        return cls(
            transcription="",
            success=False,
            error_message=error
        )
