"""
Helpers para cargar el catálogo de modelos desde configs/models.yaml.
"""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

import yaml

from .models import LLMModel


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MODELS_YAML = REPO_ROOT / "configs" / "models.yaml"


def load_models_yaml(path: Optional[Path] = None) -> List[LLMModel]:
    """Carga la lista de LLMModel desde un YAML."""
    yaml_path = Path(path) if path else DEFAULT_MODELS_YAML
    with yaml_path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    raw_models = data.get("models", [])
    return [LLMModel(**entry) for entry in raw_models]


def models_by_id(path: Optional[Path] = None) -> Dict[str, LLMModel]:
    """Devuelve un dict {model_id: LLMModel}."""
    return {m.model_id: m for m in load_models_yaml(path)}


def get_model(model_id: str, path: Optional[Path] = None) -> LLMModel:
    """Atajo: obtiene un LLMModel por su model_id."""
    catalog = models_by_id(path)
    if model_id not in catalog:
        raise KeyError(
            f"Modelo {model_id!r} no está en {path or DEFAULT_MODELS_YAML}. "
            f"Disponibles: {list(catalog)}"
        )
    return catalog[model_id]
