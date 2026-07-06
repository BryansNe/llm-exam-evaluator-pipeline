"""
Origen: utils/strategies/transcription/base.py
Cambios: imports relativos.
"""
from abc import ABC, abstractmethod
from typing import List
from pathlib import Path

from .schemas import PromptContext, TranscriptionResult

from langchain_core.language_models.chat_models import BaseChatModel

class TranscriptionStrategy(ABC):
    """
    Abstract Strategy Interface for transcription generation.

    Each concrete strategy (Mock, OpenAI, Gemini, LangChain, etc.)
    must implement the generate_transcript method.
    """

    @abstractmethod
    def generate_transcript(
        self,
        files: List[Path],
        llm: BaseChatModel,
        prompt_context: PromptContext,
        temperature: float = 0.7,
        max_tokens: int = 2000
    ) -> TranscriptionResult:
        """
        Generate a transcription from the provided files using the prompt context.

        Args:
            files: List of file paths to process (images, PDFs, etc.)
            prompt_context: PromptContext object containing all prompt information
            temperature: LLM temperature setting (0.0 - 1.0)
            max_tokens: Maximum tokens for the response

        Returns:
            TranscriptionResult containing the transcription text and usage data
        """
        pass

    def get_strategy_name(self) -> str:
        """Returns the name of this strategy for logging/tracking."""
        return self.__class__.__name__
