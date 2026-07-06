"""
src/store.py
============
Persistencia estructurada de las corridas del pipeline.

Cada corrida del pipeline produce un objeto ``Transcription`` (Pydantic) con
toda la información necesaria para reproducirla: prompt, modelo, temperatura,
tokens, latencia, respuesta. Este módulo se encarga de **guardarlo a disco
de forma indexada y consultable**, sin requerir Django ni una DB pesada.

Estructura en disco
-------------------

    results/
    ├── <run_name>/                          ← una corpeta por corrida lógica
    │   ├── records/
    │   │   ├── 0001_T0.7_claude-sonnet-4-6.json
    │   │   ├── 0002_T0.7_claude-sonnet-4-6.json
    │   │   └── ...
    │   ├── index.jsonl                      ← una línea por record (rápido de leer)
    │   └── manifest.json                    ← metadatos de la corrida (timestamp, autor)
    └── <otra_corrida>/...

Opcionalmente se puede activar persistencia en SQLite (``sqlite=True``) para
queries SQL directas sobre los runs:

    results/runs.db
        tabla `records` con columnas:
            id, run_name, record_type, model_id, provider, temperature,
            max_tokens, prompt_title, prompt_type, status, input_tokens,
            output_tokens, reasoning_tokens, latency_ms, created_at,
            json_path

Uso típico
----------
    from src.pipeline import analyze
    from src.store import RunStore

    with RunStore("results/exp_temp_sweep_001", sqlite=True) as store:
        for temp in [0.0, 0.3, 0.7, 1.0]:
            for r in range(3):
                record = analyze(
                    llm_model=llm, base_prompt=prompt,
                    target_text=transcripcion, rubric="rubrica.md",
                    temperature=temp,
                )
                store.save(record, extra={"repeat": r})

    # Más adelante, en un notebook:
    df = RunStore.load_dataframe("results/exp_temp_sweep_001")
    df.groupby("temperature")["latency_ms"].mean().plot.bar()
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Union

import pandas as pd

from .models import Transcription


# =============================================================================
# Helpers de bajo nivel
# =============================================================================
def _safe_filename(s: str, maxlen: int = 60) -> str:
    """Sanitiza un string para usar como parte de un nombre de archivo."""
    keep = []
    for ch in s:
        if ch.isalnum() or ch in ("-", "_", "."):
            keep.append(ch)
        else:
            keep.append("_")
    out = "".join(keep).strip("_")
    return (out or "unnamed")[:maxlen]


def _record_filename(record: Transcription, seq: int) -> str:
    model = (record.llm_config.model_id if record.llm_config else "no-model")
    temp = f"T{record.temperature}"
    rt = record.record_type.value if hasattr(record.record_type, "value") else str(record.record_type)
    return f"{seq:04d}_{rt}_{temp}_{_safe_filename(model)}.json"


def _record_summary(record: Transcription, json_path: Optional[Path] = None) -> dict:
    """
    Resumen plano del record para indexación (JSONL e índice SQLite).
    Excluye campos pesados como raw_response/reviewed_text.
    """
    usage = (record.metadata or {}).get("usage", {}) if isinstance(record.metadata, dict) else {}
    if not isinstance(usage, dict):
        usage = {}

    rt = record.record_type.value if hasattr(record.record_type, "value") else str(record.record_type)
    status = record.status.value if hasattr(record.status, "value") else str(record.status)

    return {
        "id": record.id,
        "record_type": rt,
        "status": status,
        "model_id": record.llm_config.model_id if record.llm_config else None,
        "provider": (
            record.llm_config.provider.value
            if record.llm_config and hasattr(record.llm_config.provider, "value")
            else (record.llm_config.provider if record.llm_config else None)
        ),
        "temperature": record.temperature,
        "max_tokens": record.max_tokens,
        "prompt_title": record.prompt.title if record.prompt else None,
        "prompt_type": (
            record.prompt.type.value
            if record.prompt and hasattr(record.prompt.type, "value")
            else (record.prompt.type if record.prompt else None)
        ),
        "assignment_code": record.assignment_code,
        "student_id": record.student_id,
        "evaluation_num": record.evaluation_num,
        "year": record.year,
        "input_tokens": usage.get("input_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0),
        "reasoning_tokens": usage.get("reasoning_tokens", 0),
        "total_tokens": usage.get("total_tokens", 0),
        "latency_ms": usage.get("latency_ms", 0),
        "created_at": (record.created_at.isoformat() if record.created_at else None),
        "source_record_id": record.source_record_id,
        "json_path": str(json_path) if json_path else None,
    }


# =============================================================================
# RunStore
# =============================================================================
class RunStore:
    """
    Almacén de runs. Use ``with RunStore(...) as store: store.save(record)``.

    Args:
        root:      carpeta donde se guardará la corrida. Si no existe, se crea.
                   Por convención: ``results/<nombre_experimento>``.
        sqlite:    si True, también escribe un SQLite en ``<root>/../runs.db``.
        run_name:  nombre lógico de la corrida (default: nombre de la carpeta).
        manifest:  dict opcional con metadatos extra (autor, hipótesis, etc.).
    """

    SQLITE_FILENAME = "runs.db"

    def __init__(
        self,
        root: Union[str, Path],
        *,
        sqlite: bool = False,
        run_name: Optional[str] = None,
        manifest: Optional[dict] = None,
    ):
        self.root = Path(root)
        self.records_dir = self.root / "records"
        self.records_dir.mkdir(parents=True, exist_ok=True)

        self.run_name = run_name or self.root.name
        self.index_path = self.root / "index.jsonl"
        self.manifest_path = self.root / "manifest.json"

        # Escribir manifest si no existe
        if not self.manifest_path.exists():
            base_manifest = {
                "run_name": self.run_name,
                "created_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "records_count": 0,
            }
            if manifest:
                base_manifest.update(manifest)
            self.manifest_path.write_text(
                json.dumps(base_manifest, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

        # Contador en memoria (se rehidrata al abrir si ya hay records)
        existing = list(self.records_dir.glob("*.json"))
        self._seq = len(existing)

        # SQLite opcional
        self._sqlite_conn: Optional[sqlite3.Connection] = None
        if sqlite:
            db_path = self.root.parent / self.SQLITE_FILENAME
            self._sqlite_conn = sqlite3.connect(db_path)
            self._init_sqlite()

    # --- context manager ---
    def __enter__(self) -> "RunStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        if self._sqlite_conn:
            self._sqlite_conn.commit()
            self._sqlite_conn.close()
            self._sqlite_conn = None

    # --- persistencia individual ---
    def save(self, record: Transcription, *, extra: Optional[dict] = None) -> Path:
        """Guarda un record y devuelve la ruta del JSON creado."""
        self._seq += 1
        # Asigna un id local si el record no trae uno
        if record.id is None:
            record.id = self._seq

        filename = _record_filename(record, self._seq)
        path = self.records_dir / filename

        # Guarda el record completo
        path.write_text(record.model_dump_json(indent=2), encoding="utf-8")

        # Append al índice JSONL (resumen plano, sin texto pesado)
        summary = _record_summary(record, json_path=path.relative_to(self.root))
        if extra:
            summary["extra"] = extra
        with self.index_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(summary, ensure_ascii=False) + "\n")

        # SQLite (opcional)
        if self._sqlite_conn is not None:
            self._insert_sqlite(summary)

        # Actualiza manifest.records_count
        self._touch_manifest()
        return path

    def save_many(self, records: Iterable[Transcription]) -> List[Path]:
        return [self.save(r) for r in records]

    # --- lectura ---
    @staticmethod
    def load_records(root: Union[str, Path]) -> List[Transcription]:
        """Carga todos los records de una corrida como lista de Transcription."""
        root = Path(root)
        out = []
        for path in sorted((root / "records").glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            out.append(Transcription(**data))
        return out

    @staticmethod
    def load_index(root: Union[str, Path]) -> List[dict]:
        """Carga index.jsonl como lista de dicts (resumen, sin texto pesado)."""
        root = Path(root)
        idx = root / "index.jsonl"
        if not idx.exists():
            return []
        out = []
        with idx.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    out.append(json.loads(line))
        return out

    @staticmethod
    def load_dataframe(root: Union[str, Path]) -> pd.DataFrame:
        """
        Devuelve un DataFrame con el resumen de cada record. Listo para
        groupby / plot directo desde notebooks.
        """
        return pd.DataFrame(RunStore.load_index(root))

    # --- internos: SQLite ---
    def _init_sqlite(self) -> None:
        cur = self._sqlite_conn.cursor()
        cur.execute("""
            CREATE TABLE IF NOT EXISTS records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_name TEXT,
                record_id INTEGER,
                record_type TEXT,
                status TEXT,
                model_id TEXT,
                provider TEXT,
                temperature REAL,
                max_tokens INTEGER,
                prompt_title TEXT,
                prompt_type TEXT,
                assignment_code TEXT,
                student_id TEXT,
                evaluation_num INTEGER,
                year INTEGER,
                input_tokens INTEGER,
                output_tokens INTEGER,
                reasoning_tokens INTEGER,
                total_tokens INTEGER,
                latency_ms INTEGER,
                created_at TEXT,
                source_record_id INTEGER,
                json_path TEXT
            )
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_run ON records(run_name)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_model ON records(model_id)")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_temp ON records(temperature)")
        self._sqlite_conn.commit()

    def _insert_sqlite(self, summary: dict) -> None:
        cur = self._sqlite_conn.cursor()
        cur.execute("""
            INSERT INTO records (
                run_name, record_id, record_type, status, model_id, provider,
                temperature, max_tokens, prompt_title, prompt_type,
                assignment_code, student_id, evaluation_num, year,
                input_tokens, output_tokens, reasoning_tokens, total_tokens,
                latency_ms, created_at, source_record_id, json_path
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """, (
            self.run_name, summary.get("id"), summary.get("record_type"),
            summary.get("status"), summary.get("model_id"), summary.get("provider"),
            summary.get("temperature"), summary.get("max_tokens"),
            summary.get("prompt_title"), summary.get("prompt_type"),
            summary.get("assignment_code"), summary.get("student_id"),
            summary.get("evaluation_num"), summary.get("year"),
            summary.get("input_tokens"), summary.get("output_tokens"),
            summary.get("reasoning_tokens"), summary.get("total_tokens"),
            summary.get("latency_ms"), summary.get("created_at"),
            summary.get("source_record_id"), summary.get("json_path"),
        ))

    def _touch_manifest(self) -> None:
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except Exception:
            data = {"run_name": self.run_name, "created_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")}
        data["records_count"] = self._seq
        data["updated_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        self.manifest_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


# =============================================================================
# Funciones standalone (no requieren context manager)
# =============================================================================
def save_record(
    record: Transcription,
    root: Union[str, Path] = "results/default",
) -> Path:
    """Atajo: guarda un único record en results/default/ (o donde se indique)."""
    with RunStore(root) as store:
        return store.save(record)


def load_records(root: Union[str, Path]) -> List[Transcription]:
    return RunStore.load_records(root)


def load_dataframe(root: Union[str, Path]) -> pd.DataFrame:
    return RunStore.load_dataframe(root)


__all__ = ["RunStore", "save_record", "load_records", "load_dataframe"]
