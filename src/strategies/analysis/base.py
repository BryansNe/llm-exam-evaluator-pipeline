"""
Origen: utils/strategies/analysis/base.py
Cambios: imports relativos + se importa Prompt desde src/models.py (reemplazo
sin-Django del modelo original prompts/models.py).
"""
from abc import ABC, abstractmethod
from typing import List, Optional
from langchain_core.language_models.chat_models import BaseChatModel

from .schemas import AnalysisInputs, AnalysisResult
from ...models import Prompt

class AnalysisStrategy(ABC):
    """
    Abstract Strategy Interface for technical analysis generation.
    """

    @abstractmethod
    def generate_analysis(
        self,
        inputs: AnalysisInputs,
        llm: BaseChatModel,
        base_prompt: Prompt,
        temperature: float = 0.7,
        max_tokens: int = 4000
    ) -> AnalysisResult:
        """
        Generate analysis based on inputs and base prompt.
        """
        pass

    @abstractmethod
    async def agenerate_analysis(
        self,
        inputs: AnalysisInputs,
        llm: BaseChatModel,
        base_prompt: Prompt,
        temperature: float = 0.7,
        max_tokens: int = 4000
    ) -> AnalysisResult:
        """
        Async version of generate_analysis.
        """
        pass

    @abstractmethod
    def preview_prompt(
        self,
        inputs: AnalysisInputs,
        base_prompt: Prompt
    ) -> dict:
        """
        Preview the constructed prompt (System and User messages).
        Returns:
            dict: {'system': str, 'user': str}
        """
        pass

    def get_strategy_name(self) -> str:
        return self.__class__.__name__
