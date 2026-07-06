"""
Smoke test: verifica que todos los módulos del paquete src/ se importan sin
errores. Sirve como guard-rail post-migración para garantizar que no quedaron
imports rotos hacia Django o hacia el paquete original.

Ejecutar:
    python -m pytest tests/ -v
o:
    python tests/test_smoke_imports.py
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


MODULES = [
    "src",
    "src.models",
    "src.configs",
    "src.files",
    "src.usage_normalizer",
    "src.record_utils",
    "src.llm_factory",
    "src.pipeline",
    "src.scoring",
    "src.metrics",
    "src.pricing",
    "src.store",
    "src.experiment_log",
    "src.converters",
    "src.encryption",
    "src.encryption.encryption_interface",
    "src.encryption.fernet_encryptor",
    "src.strategies",
    "src.strategies.registry",
    "src.strategies.analysis",
    "src.strategies.analysis.base",
    "src.strategies.analysis.langchain",
    "src.strategies.analysis.schemas",
    "src.strategies.transcription",
    "src.strategies.transcription.base",
    "src.strategies.transcription.langchain",
    "src.strategies.transcription.mock_strategy",
    "src.strategies.transcription.response_parser",
    "src.strategies.transcription.schemas",
    "src.services",
    "src.services.transcription_service",
    "src.services.analysis_service",
    "src.services.export_service",
    "src.services.prompt_service",
    "src.importers",
    "src.importers.import_legacy_records",
]


def test_all_modules_import():
    failures = []
    for name in MODULES:
        try:
            importlib.import_module(name)
        except Exception as e:  # noqa: BLE001
            failures.append((name, repr(e)))
    if failures:
        msg = "\n".join(f"  - {n}: {e}" for n, e in failures)
        raise AssertionError(f"Failed to import {len(failures)} modules:\n{msg}")


if __name__ == "__main__":
    test_all_modules_import()
    print("OK — all modules imported.")
