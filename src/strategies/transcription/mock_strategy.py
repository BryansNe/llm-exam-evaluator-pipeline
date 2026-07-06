"""
Origen: utils/strategies/transcription/mock_strategy.py
Cambios:
  - imports relativos
  - se agrega parámetro `llm` al método generate_transcript para que cumpla
    con la firma de la clase abstracta TranscriptionStrategy (en el original
    estaba mal: ABC declara `llm` pero el mock lo omitía). Bug-fix mínimo.
"""
import time
from typing import List, Optional
from pathlib import Path

from langchain_core.language_models.chat_models import BaseChatModel

from .base import TranscriptionStrategy
from .schemas import (
    PromptContext,
    TranscriptionResult,
    UsageData
)


class MockTranscriptionStrategy(TranscriptionStrategy):
    """
    Mock strategy that simulates LLM transcription.
    Useful for testing UI and workflow without API costs.
    """

    def __init__(self, simulated_latency_ms: int = 1500):
        """
        Args:
            simulated_latency_ms: Artificial delay to simulate LLM processing time
        """
        self.simulated_latency_ms = simulated_latency_ms

    def generate_transcript(
        self,
        files: List[Path],
        llm: Optional[BaseChatModel] = None,
        prompt_context: Optional[PromptContext] = None,
        temperature: float = 0.7,
        max_tokens: int = 2000
    ) -> TranscriptionResult:
        """
        Generate a mock transcription with sample Markdown/LaTeX content.
        """
        start_time = time.time()

        # Simulate processing delay
        time.sleep(self.simulated_latency_ms / 1000)

        file_count = len(files)
        file_names = [f.name if isinstance(f, Path) else str(f) for f in files]
        prompt_preview = (
            prompt_context.instructions[0][:50]
            if (prompt_context and prompt_context.instructions)
            else "N/A"
        )

        # Generate mock transcription with Markdown and LaTeX
        transcription = self._generate_mock_content(
            file_count=file_count,
            file_names=file_names,
            prompt_preview=prompt_preview,
            prompt_title=prompt_context.title if prompt_context else "MockPrompt"
        )

        # Calculate mock usage data
        latency_ms = int((time.time() - start_time) * 1000)
        prompt_text_len = len(prompt_context.to_prompt_text()) if prompt_context else 0
        mock_input_tokens = 150 + (prompt_text_len // 4)
        mock_output_tokens = len(transcription) // 4

        usage = UsageData(
            input_tokens=mock_input_tokens,
            output_tokens=mock_output_tokens,
            total_tokens=mock_input_tokens + mock_output_tokens,
            cache_read_tokens=0,
            cache_creation_tokens=0,
            model="mock-gpt-4-vision",
            latency_ms=latency_ms,
            cost_input_usd=0.0,
            cost_output_usd=0.0,
            cost_reasoning_usd=0.0,
            cost_cache_read_usd=0.0,
            cost_cache_write_usd=0.0,
            cost_total_usd=0.0,
            cost_usd=0.0,
            pricing_known=True,
            pricing_verified_at=None,
            extra={"strategy": "MockTranscriptionStrategy", "simulated": True}
        )

        return TranscriptionResult(
            transcription=transcription,
            usage=usage,
            success=True
        )

    def _generate_mock_content(
        self,
        file_count: int,
        file_names: List[str],
        prompt_preview: str,
        prompt_title: str
    ) -> str:
        """Generate realistic mock transcription content."""

        files_list = "\n".join(f"- `{name}`" for name in file_names[:5])
        if file_count > 5:
            files_list += f"\n- ... and {file_count - 5} more files"

        return f'''# Transcription Result

> **Prompt Used:** {prompt_title}
> **Files Processed:** {file_count}

## Processed Files
{files_list}

---

## Mathematical Content Detected

The document contains the **Quadratic Formula**:

$$ x = \\frac{{-b \\pm \\sqrt{{b^2 - 4ac}}}}{{2a}} $$

### Derivation Steps

Starting from: $ax^2 + bx + c = 0$

1. Divide by $a$: $x^2 + \\frac{{b}}{{a}}x + \\frac{{c}}{{a}} = 0$
2. Complete the square
3. Solve for $x$

## Text Analysis

The handwriting analysis indicates:
- **Clarity Score:** 8.5/10
- **Language:** Spanish/Mathematical notation
- **Content Type:** Academic exercise

### Key Observations

| Element | Detection | Confidence |
|---------|-----------|------------|
| Equations | Yes | 95% |
| Diagrams | No | - |
| Tables | Partial | 72% |

---

*This is a **mock response** generated for testing purposes.*
*Prompt instruction preview: "{prompt_preview}..."*
'''
