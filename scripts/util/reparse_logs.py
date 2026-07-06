"""
scripts/util/reparse_logs.py
============================
Re-extrae `parsed_score_total` de cada `experiment_log.jsonl` usando el
`TotalScoreExtractor` actual sobre el `raw_response` guardado en
`records/0NNN_*.json`. Necesario después de cualquier cambio en el extractor
para que los logs reflejen el parser nuevo sin re-correr el LLM.

Uso:
    python scripts/util/reparse_logs.py results/demo/mi_run
    python scripts/util/reparse_logs.py results/demo/run1 results/demo/run2 ...

Hace un backup `experiment_log.jsonl.bak_<timestamp>_reparse` antes de
sobreescribir. También recomputa `delta_ayud` y `delta_prof` cuando el ground
truth está presente, para mantener la consistencia interna del log.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

# Permitir import desde la raíz del repo (scripts/util/ -> parents[2] = raíz)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.scoring import TotalScoreExtractor  # noqa: E402


def reparse_run(run_dir: Path, extractor: TotalScoreExtractor) -> dict:
    log_path = run_dir / "experiment_log.jsonl"
    records_dir = run_dir / "records"
    if not log_path.exists():
        return {"run": str(run_dir), "error": "no experiment_log.jsonl"}
    if not records_dir.exists():
        return {"run": str(run_dir), "error": "no records/ dir"}

    rows = [
        json.loads(l) for l in log_path.read_text(encoding="utf-8").splitlines() if l.strip()
    ]

    # Backup
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = log_path.with_suffix(f".jsonl.bak_{ts}_reparse")
    backup.write_text(log_path.read_text(encoding="utf-8"), encoding="utf-8")

    changes = []
    for r in rows:
        raw_path = r.get("raw_output_path")
        if not raw_path:
            continue
        # raw_output_path es relativo a la carpeta del run
        rec_file = run_dir / raw_path
        if not rec_file.exists():
            # Probar con records/ explícito
            rec_file = records_dir / Path(raw_path).name
        if not rec_file.exists():
            continue
        rec = json.loads(rec_file.read_text(encoding="utf-8"))
        raw = rec.get("raw_response") or rec.get("reviewed_text") or ""
        if not raw:
            continue
        new_val = extractor.extract(raw)
        old_val = r.get("parsed_score_total")
        # GUARDIA: si el nuevo extractor devuelve None pero el anterior tenía
        # un valor válido, conservamos el viejo. Evita borrar puntajes válidos
        # cuando una versión nueva del extractor empeora frente a algún caso
        # edge.
        if new_val is None and old_val is not None:
            # No sobrescribimos. Reportar como "kept" para visibilidad.
            changes.append((r.get("student_id"), old_val, "KEPT (extractor returned None)"))
        elif new_val != old_val:
            changes.append((r.get("student_id"), old_val, new_val))
            r["parsed_score_total"] = new_val
        # Recompute deltas si hay GT
        # Tomar el valor efectivo (puede ser el nuevo o el viejo conservado).
        effective_val = r.get("parsed_score_total")
        if effective_val is not None:
            new_val = effective_val  # reasignar para la lógica siguiente
            gt_ayud = r.get("ground_truth_ayud_total")
            gt_prof = r.get("ground_truth_prof_total")
            r["delta_ayud"] = (
                round(new_val - gt_ayud, 4) if isinstance(gt_ayud, (int, float)) else None
            )
            r["delta_prof"] = (
                round(new_val - gt_prof, 4) if isinstance(gt_prof, (int, float)) else None
            )

    # Reescribir log
    out = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
    log_path.write_text(out, encoding="utf-8")
    return {
        "run": run_dir.name,
        "rows": len(rows),
        "changed": len(changes),
        "changes": changes,
        "backup": backup.name,
    }


def main():
    parser = argparse.ArgumentParser(description="Re-extrae parsed_score_total con el extractor actual.")
    parser.add_argument("runs", nargs="+", type=Path, help="Carpeta(s) de run con experiment_log.jsonl + records/")
    args = parser.parse_args()
    extractor = TotalScoreExtractor(scale=(0.0, 100.0))
    for run in args.runs:
        report = reparse_run(run, extractor)
        print(f"\n=== {report.get('run', run)} ===")
        if "error" in report:
            print(f"  ERROR: {report['error']}")
            continue
        print(f"  rows: {report['rows']}")
        print(f"  changed: {report['changed']}")
        print(f"  backup: {report['backup']}")
        for sid, old, new in report["changes"]:
            print(f"    {sid}: {old} -> {new}")


if __name__ == "__main__":
    main()
