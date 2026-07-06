"""
Origen: utils/strategies/registry.py
Cambios: solo el path del import.
"""
from typing import Dict, Type, List

from .analysis.base import AnalysisStrategy
from .analysis.langchain import LangChainAnalysisStrategy


class StrategyRegistry:
    _strategies: Dict[str, Type[AnalysisStrategy]] = {
        "langchain_standard": LangChainAnalysisStrategy
        # Add more strategies here
    }

    @classmethod
    def get_strategy_class(cls, strategy_id: str) -> Type[AnalysisStrategy]:
        return cls._strategies.get(strategy_id)

    @classmethod
    def list_strategies(cls) -> List[dict]:
        return [
            {"id": k, "name": v.__name__} for k, v in cls._strategies.items()
        ]

    @classmethod
    def get_default_strategy_id(cls) -> str:
        return "langchain_standard"
