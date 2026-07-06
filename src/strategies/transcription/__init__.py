"""
Origen: utils/strategies/transcription/__init__.py
Cambios: imports relativos.
"""
from .base import TranscriptionStrategy
from .schemas import PromptContext, TranscriptionResult
from .mock_strategy import MockTranscriptionStrategy
from .langchain import LangChainTranscriptionStrategy
from src.strategies.transcription.mock_strategy import MockTranscriptionStrategy
__all__ = [
    'TranscriptionStrategy',
    'PromptContext',
    'TranscriptionResult',
    'MockTranscriptionStrategy',
    'LangChainTranscriptionStrategy'
]
