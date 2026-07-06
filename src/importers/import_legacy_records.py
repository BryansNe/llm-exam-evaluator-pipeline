"""
Origen: transcriptions/management/commands/import_legacy_records.py
Cambios:
  - se elimina la dependencia de Django (BaseCommand, transaction.atomic, ORM).
  - el script ahora se ejecuta directamente con `python -m src.importers.import_legacy_records`
    o como librería importable.
  - los registros importados se devuelven como objetos Pydantic
    (src.models.Transcription) o se persisten directamente en una sqlite destino
    via SQL plano.
  - las filas de FEEDBACK del legacy SE CONSERVAN en la importación: el
    objetivo del importer es preservar el archivo histórico completo.
    Lo que NO se hace es generar feedback NUEVO desde esta versión core.

Uso (CLI):
    python -m src.importers.import_legacy_records \
        --source /ruta/a/legacy.sqlite \
        --dry-run

    python -m src.importers.import_legacy_records \
        --source /ruta/a/legacy.sqlite \
        --commit \
        --output records.jsonl
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from ..models import (
    Assignment,
    EvaluationType,
    LLMModel,
    Period,
    Provider,
    RecordType,
    Status,
    Transcription,
)


LEGACY_TABLES = {
    RecordType.TRANSCRIPTION: "domains_evaluatortranscriptions",
    RecordType.TECHNICAL_ANALYSIS: "domains_evaluatortechnicalanalysis",
    RecordType.FEEDBACK: "domains_evaluatorfeedbacks",
}

# Mapa opcional: código de curso del sistema legacy -> (slug, nombre legible).
# Ajusta este diccionario a tus propios códigos de asignatura si los tienes.
ASSIGNMENT_CODE_MAP = {
    "": ("otro", "Otro"),
}


# =============================================================================
# Helpers de coerción
# =============================================================================
def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _positive_int(value: Any, default: int) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        return default
    return v if v > 0 else default


def _float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _bool(value: Any) -> bool:
    return bool(value)


def _safe_json(value: Any):
    text = _clean_text(value)
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def _evaluation_type(value: Any) -> str:
    text = _clean_text(value)
    if text in {item.value for item in EvaluationType}:
        return text
    return EvaluationType.OTRO.value


def _period(value: Any) -> str:
    text = _clean_text(value)
    if text in {item.value for item in Period}:
        return text
    return Period.OTRO.value


def _infer_provider(model_id: str) -> Provider:
    normalized = _clean_text(model_id).lower()
    if "gemini" in normalized:
        return Provider.GOOGLE
    if "claude" in normalized:
        return Provider.ANTHROPIC
    return Provider.OPENAI


def _parse_legacy_datetime(value: Any) -> Optional[datetime]:
    text = _clean_text(value)
    if not text:
        return None
    for fmt in (None, "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.fromisoformat(text) if fmt is None else datetime.strptime(text, fmt)
        except (ValueError, TypeError):
            continue
    return None


def _source_files(value: Any) -> List[str]:
    text = _clean_text(value)
    if not text:
        return []
    parsed = _safe_json(text)
    if isinstance(parsed, list):
        return [_clean_text(x) for x in parsed if _clean_text(x)]
    return [part.strip() for part in text.split(",") if part.strip()]


def _assignment_target(old_code: Any, old_name: Any):
    code = _clean_text(old_code)
    if code in ASSIGNMENT_CODE_MAP:
        return ASSIGNMENT_CODE_MAP[code]
    normalized_name = _clean_text(old_name)
    if normalized_name:
        slug = normalized_name.lower().replace(" ", "-")
        return slug, normalized_name
    return "otro", "Otro"


# =============================================================================
# Importer
# =============================================================================
class LegacyImporter:
    def __init__(self, source_path: Path, *, source_key: str = "evaluabot_OLD", limit: Optional[int] = None):
        self.source_path = source_path
        self.source_key = source_key
        self.limit = limit
        self.connection: Optional[sqlite3.Connection] = None
        self.categories: Dict[Any, Dict[str, Any]] = {}
        self.old_users: Dict[Any, Dict[str, Any]] = {}

    # --- conexión ---
    def __enter__(self):
        self.connection = sqlite3.connect(self.source_path)
        self.connection.row_factory = sqlite3.Row
        self._assert_legacy_schema()
        self.categories = self._load_categories()
        self.old_users = self._load_old_users()
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.connection:
            self.connection.close()

    # --- schema check ---
    def _assert_legacy_schema(self):
        existing = {
            row["name"]
            for row in self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        missing = sorted(set(LEGACY_TABLES.values()) - existing)
        if missing:
            raise RuntimeError(f"Legacy database is missing tables: {', '.join(missing)}")

    def _load_categories(self):
        categories = {}
        try:
            for row in self.connection.execute(
                "SELECT id, name, description, is_public FROM domains_recordscategory"
            ):
                categories[row["id"]] = {
                    "id": row["id"],
                    "name": row["name"],
                    "description": row["description"],
                    "is_public": _bool(row["is_public"]),
                }
        except sqlite3.OperationalError:
            pass  # tabla opcional en algunas BDs legacy
        return categories

    def _load_old_users(self):
        users = {}
        try:
            for row in self.connection.execute(
                "SELECT id, username, email, first_name, last_name, role FROM domains_customuser"
            ):
                users[row["id"]] = dict(row)
        except sqlite3.OperationalError:
            pass
        return users

    # --- iteración ---
    def _rows(self, table: str) -> Iterable[sqlite3.Row]:
        sql = f"SELECT * FROM {table} ORDER BY id"
        if self.limit:
            sql = f"{sql} LIMIT {int(self.limit)}"
        return self.connection.execute(sql)

    def _count_rows(self, table: str) -> int:
        sql = f"SELECT COUNT(*) FROM {table}"
        if self.limit:
            sql = f"SELECT COUNT(*) FROM (SELECT id FROM {table} ORDER BY id LIMIT {int(self.limit)})"
        return self.connection.execute(sql).fetchone()[0]

    def collect_counts(self) -> Dict[RecordType, int]:
        return {rt: self._count_rows(table) for rt, table in LEGACY_TABLES.items()}

    # --- conversión ---
    def _make_llm(self, model_id: str, cache: Dict[str, LLMModel]) -> LLMModel:
        clean = _clean_text(model_id) or "legacy-unknown"
        if clean in cache:
            return cache[clean]
        provider = _infer_provider(clean)
        llm = LLMModel(
            provider=provider,
            model_id=clean,
            description="Legacy model identifier imported from the old evaluator database.",
            is_legacy=True,
        )
        cache[clean] = llm
        return llm

    def _make_assignment(self, old_code: Any, old_name: Any, cache: Dict[str, Assignment]) -> Assignment:
        slug, display = _assignment_target(old_code, old_name)
        if slug in cache:
            return cache[slug]
        a = Assignment(name=slug, display_name=display)
        cache[slug] = a
        return a

    def _metadata(self, *, record_type: RecordType, table: str, row: sqlite3.Row,
                  source_record_id: Optional[int] = None, extra: Optional[dict] = None) -> dict:
        legacy = {
            "source_key": self.source_key,
            "table": table,
            "id": row["id"],
            "old_model": _clean_text(row["model"]),
        }
        meta = {"type": record_type.value, "legacy": legacy}
        if source_record_id is not None:
            meta["source_record_id"] = source_record_id
        if extra:
            meta["legacy_context"] = {k: v for k, v in extra.items() if v is not None}
        return meta

    def _to_transcription(self, row: sqlite3.Row, llm_cache, assignment_cache) -> Transcription:
        return Transcription(
            record_type=RecordType.TRANSCRIPTION,
            status=Status.COMPLETED,
            llm_config=self._make_llm(row["model"], llm_cache),
            assignment=self._make_assignment(row["assignment_id"], row["assignment_name"], assignment_cache),
            assignment_code=_clean_text(row["assignment_id"]),
            student_id=_clean_text(row["student_id"]),
            evaluation_type=_evaluation_type(row["evaluation_type"]),
            evaluation_num=_positive_int(row["evaluation_num"], 1),
            period=_period(row["academic_period"]),
            year=_positive_int(row["year"], 2025),
            temperature=_float(row["temperature"], 0.7),
            max_tokens=_positive_int(row["max_tokens"], 2000),
            source_files=_source_files(row["loaded_files"]),
            raw_response=_clean_text(row["model_response"]),
            reviewed_text=_clean_text(row["reviewed_response"]),
            metadata=self._metadata(
                record_type=RecordType.TRANSCRIPTION,
                table=LEGACY_TABLES[RecordType.TRANSCRIPTION],
                row=row,
                extra={
                    "quality": row["quality"],
                    "comments": row["comments"],
                    "input_tokens": row["input_tokens"],
                    "output_tokens": row["output_tokens"],
                    "date_init": row["date_init"],
                    "date_end": row["date_end"],
                },
            ),
            created_at=_parse_legacy_datetime(row["date_init"]),
            updated_at=_parse_legacy_datetime(row["date_end"]),
        )

    def _to_technical(self, row: sqlite3.Row, source: Transcription, llm_cache, assignment_cache) -> Transcription:
        return Transcription(
            record_type=RecordType.TECHNICAL_ANALYSIS,
            status=Status.COMPLETED,
            source_record_id=source.id,
            llm_config=self._make_llm(row["model"], llm_cache),
            assignment=self._make_assignment(row["assignment_id"], row["assignment_name"], assignment_cache),
            assignment_code=_clean_text(row["assignment_id"]),
            student_id=_clean_text(row["student_id"]),
            evaluation_type=_evaluation_type(row["evaluation_type"]),
            evaluation_num=_positive_int(row["evaluation_num"], 1),
            period=_period(row["academic_period"]),
            year=_positive_int(row["year"], 2025),
            temperature=_float(row["temperature"], 0.7),
            max_tokens=_positive_int(row["max_tokens"], 2000),
            raw_response=_clean_text(row["model_response"]),
            reviewed_text=_clean_text(row["reviewed_response"]),
            metadata=self._metadata(
                record_type=RecordType.TECHNICAL_ANALYSIS,
                table=LEGACY_TABLES[RecordType.TECHNICAL_ANALYSIS],
                row=row,
                source_record_id=source.id,
                extra={
                    "legacy_transcription_id": row["transcription_id_id"],
                    "rubric_name": row["rubric_name"],
                    "pauta_name": row["pauta_name"],
                    "input_tokens": row["input_tokens"],
                    "output_tokens": row["output_tokens"],
                },
            ),
        )

    def _to_feedback(self, row: sqlite3.Row, source: Transcription, llm_cache) -> Transcription:
        # NOTA: bloque de feedback no usado para GENERAR retroalimentación en
        # esta versión, pero SÍ se conserva el ARCHIVADO de los registros
        # legacy (objetivo del importer).
        return Transcription(
            record_type=RecordType.FEEDBACK,
            status=Status.COMPLETED,
            source_record_id=source.id,
            llm_config=self._make_llm(row["model"], llm_cache),
            assignment=source.assignment,
            assignment_code=source.assignment_code,
            student_id=source.student_id,
            evaluation_type=source.evaluation_type,
            evaluation_num=source.evaluation_num,
            period=source.period,
            year=source.year,
            temperature=_float(row["temperature"], 0.7),
            max_tokens=_positive_int(row["max_tokens"], 2000),
            raw_response=_clean_text(row["model_response"]),
            reviewed_text=_clean_text(row["reviewed_response"]),
            metadata=self._metadata(
                record_type=RecordType.FEEDBACK,
                table=LEGACY_TABLES[RecordType.FEEDBACK],
                row=row,
                source_record_id=source.id,
                extra={
                    "input_tokens": row["input_tokens"],
                    "output_tokens": row["output_tokens"],
                    "date_init": row["date_init"],
                    "date_end": row["date_end"],
                    "calification": _safe_json(row["calification"]),
                    "comments": row["comments"],
                },
            ),
        )

    # --- driver principal ---
    def run(self) -> List[Transcription]:
        results: List[Transcription] = []
        llm_cache: Dict[str, LLMModel] = {}
        assignment_cache: Dict[str, Assignment] = {}
        transcription_map: Dict[Any, Transcription] = {}
        technical_map: Dict[Any, Transcription] = {}

        next_id = 1

        for row in self._rows(LEGACY_TABLES[RecordType.TRANSCRIPTION]):
            t = self._to_transcription(row, llm_cache, assignment_cache)
            t.id = next_id
            next_id += 1
            transcription_map[row["id"]] = t
            results.append(t)

        for row in self._rows(LEGACY_TABLES[RecordType.TECHNICAL_ANALYSIS]):
            source = transcription_map.get(row["transcription_id_id"])
            if not source:
                continue
            t = self._to_technical(row, source, llm_cache, assignment_cache)
            t.id = next_id
            next_id += 1
            technical_map[row["id"]] = t
            results.append(t)

        for row in self._rows(LEGACY_TABLES[RecordType.FEEDBACK]):
            source = technical_map.get(row["technical_id_id"])
            if not source:
                continue
            t = self._to_feedback(row, source, llm_cache)
            t.id = next_id
            next_id += 1
            results.append(t)

        return results


# =============================================================================
# CLI
# =============================================================================
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Import legacy evaluator records into the unified Transcription schema.")
    p.add_argument("--source", required=True, help="Ruta al SQLite legacy.")
    p.add_argument("--source-key", default="evaluabot_OLD", help="Identificador estable del origen.")
    p.add_argument("--limit", type=int, default=None, help="Límite por tabla para pruebas.")
    p.add_argument("--output", default=None, help="Archivo de salida .jsonl. Si se omite, solo imprime resumen.")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--commit", action="store_true", help="Realmente escribe el output.")
    g.add_argument("--dry-run", action="store_true", help="Solo cuenta filas (default).")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    source_path = Path(args.source).expanduser().resolve()
    if not source_path.exists():
        print(f"Legacy database does not exist: {source_path}", file=sys.stderr)
        return 1

    with LegacyImporter(source_path, source_key=args.source_key, limit=args.limit) as imp:
        counts = imp.collect_counts()
        print(f"Source DB: {source_path}")
        print("Legacy rows found:")
        for rt, c in counts.items():
            print(f"  {rt.value}: {c}")

        if not args.commit:
            print("\nDry-run only. Use --commit and --output PATH to materialize records.")
            return 0

        records = imp.run()
        if args.output:
            out = Path(args.output)
            with out.open("w", encoding="utf-8") as fh:
                for r in records:
                    fh.write(r.model_dump_json() + "\n")
            print(f"\nWrote {len(records)} records → {out}")
        else:
            print(f"\nGenerated {len(records)} in-memory records (no --output specified).")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
