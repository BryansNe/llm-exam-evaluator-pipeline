#!/usr/bin/env python
"""
src/scripts/reprice_records.py
==============================
Migración: re-precifica records y logs de experimentos ya existentes usando el
`compute_cost` corregido de `src/pricing.py`.

Motivo: el cálculo anterior
  (a) sumaba `cost_reasoning_usd` ENCIMA de `cost_output_usd`, pero los tokens
      de reasoning ya están incluidos en `output_tokens` (doble conteo), y
  (b) dejaba el costo en `null` cuando el nombre del modelo traía sufijo de
      fecha (ej. "gpt-5.4-mini-2026-03-17") que no matcheaba la tabla.
Además, `tokens_total` se inflaba sumando reasoning aparte.

Los **tokens guardados están intactos y son correctos**; solo recalculamos el
COSTO y `total_tokens` a partir de ellos. El metadata crudo NO es recuperable en
records viejos (no se guardaba); eso aplica solo a corridas nuevas.

Qué toca:
  - results/**/records/*.json   → metadata.usage.{cost_*, total_tokens, ...}
  - results/**/experiment_log.jsonl → {cost_*, tokens_total} por línea
  - index.jsonl NO se toca (no contiene costo; su total_tokens ya es correcto).

Uso:
  python src/scripts/reprice_records.py            # DRY-RUN (no escribe)
  python src/scripts/reprice_records.py --apply     # aplica (hace backup antes)
  python src/scripts/reprice_records.py --root results/demo --apply
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except Exception:
    pass

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))

from src.pricing import compute_cost, PRICING_VERIFIED_AT  # noqa: E402


# ---------------------------------------------------------------------------
# Helpers de recálculo
# ---------------------------------------------------------------------------
def _recompute(model_id: str, *, ti: int, to: int, tr: int, tcr: int, tcw: int) -> dict:
    """Recalcula el costo con el compute_cost corregido."""
    return compute_cost(
        model_id or "",
        input_tokens=ti,
        output_tokens=to,
        reasoning_tokens=tr,
        cache_read_tokens=tcr,
        cache_creation_tokens=tcw,
    )


def _as_int(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------------------
# Procesado de un record JSON individual
# ---------------------------------------------------------------------------
def process_record_json(path: Path) -> dict | None:
    """
    Devuelve un dict con {model, old_total, new_total, new_usage} si hubo
    recálculo, o None si no aplica. NO escribe (eso lo decide el caller).
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"  [WARN] no se pudo leer {path}: {e}")
        return None

    meta = data.get("metadata") or {}
    usage = meta.get("usage") or {}
    if not usage:
        return None

    # Modelo: preferir el id canónico de la config; fallback al de usage.
    model_id = None
    llm_cfg = data.get("llm_config") or {}
    if isinstance(llm_cfg, dict):
        model_id = llm_cfg.get("model_id")
    model_id = model_id or usage.get("model")

    ti  = _as_int(usage.get("input_tokens"))
    to  = _as_int(usage.get("output_tokens"))
    tr  = _as_int(usage.get("reasoning_tokens"))
    tcr = _as_int(usage.get("cache_read_tokens"))
    tcw = _as_int(usage.get("cache_creation_tokens"))
    if (ti + to + tr + tcr + tcw) == 0:
        return None

    bd = _recompute(model_id, ti=ti, to=to, tr=tr, tcr=tcr, tcw=tcw)
    old_total = usage.get("cost_total_usd")

    new_usage = dict(usage)
    new_usage["cost_input_usd"]       = bd["cost_input_usd"]
    new_usage["cost_output_usd"]      = bd["cost_output_usd"]
    new_usage["cost_reasoning_usd"]   = bd["cost_reasoning_usd"]
    new_usage["cost_cache_read_usd"]  = bd["cost_cache_read_usd"]
    new_usage["cost_cache_write_usd"] = bd["cost_cache_write_usd"]
    new_usage["cost_total_usd"]       = bd["cost_total_usd"]
    new_usage["pricing_known"]        = bd["pricing_known"]
    new_usage["total_tokens"]         = ti + to
    if bd["cost_total_usd"] is not None:
        new_usage["cost_usd"] = bd["cost_total_usd"]
    # Sellar fecha de verificación de tarifas en la clave que el record use.
    if "verified_at" in usage:
        new_usage["verified_at"] = bd["verified_at"]
    if "pricing_verified_at" in usage:
        new_usage["pricing_verified_at"] = bd["verified_at"]

    data["metadata"]["usage"] = new_usage
    return {
        "path": path,
        "model": model_id or "unknown",
        "old_total": old_total,
        "new_total": bd["cost_total_usd"],
        "data": data,
    }


# ---------------------------------------------------------------------------
# Procesado de un experiment_log.jsonl
# ---------------------------------------------------------------------------
def process_experiment_log(path: Path) -> dict | None:
    """Recalcula costo + tokens_total por línea. Devuelve resumen + líneas nuevas."""
    try:
        raw_lines = path.read_text(encoding="utf-8").splitlines()
    except Exception as e:
        print(f"  [WARN] no se pudo leer {path}: {e}")
        return None

    new_lines: list[str] = []
    per_model: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0])  # old, new, n
    changed = False

    for line in raw_lines:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except Exception:
            new_lines.append(line)  # preservar líneas no-JSON tal cual
            continue

        model_id = entry.get("model")
        ti  = _as_int(entry.get("tokens_input"))
        to  = _as_int(entry.get("tokens_output"))
        tr  = _as_int(entry.get("tokens_reasoning"))
        tcr = _as_int(entry.get("tokens_cache_read"))
        tcw = _as_int(entry.get("tokens_cache_creation"))

        if (ti + to + tr + tcr + tcw) > 0:
            bd = _recompute(model_id, ti=ti, to=to, tr=tr, tcr=tcr, tcw=tcw)
            old_total = entry.get("cost_total_usd") or 0.0
            entry["cost_input_usd"]       = bd["cost_input_usd"]
            entry["cost_output_usd"]      = bd["cost_output_usd"]
            entry["cost_reasoning_usd"]   = bd["cost_reasoning_usd"]
            entry["cost_cache_read_usd"]  = bd["cost_cache_read_usd"]
            entry["cost_cache_write_usd"] = bd["cost_cache_write_usd"]
            entry["cost_total_usd"]       = bd["cost_total_usd"]
            entry["pricing_known"]        = bd["pricing_known"]
            entry["pricing_verified_at"]  = bd["verified_at"]
            entry["tokens_total"]         = ti + to
            agg = per_model[model_id or "unknown"]
            agg[0] += float(old_total or 0.0)
            agg[1] += float(bd["cost_total_usd"] or 0.0)
            agg[2] += 1
            changed = True

        new_lines.append(json.dumps(entry, ensure_ascii=False))

    if not changed:
        return None
    return {"path": path, "lines": new_lines, "per_model": per_model}


# ---------------------------------------------------------------------------
# Backup
# ---------------------------------------------------------------------------
def backup_file(path: Path, root: Path, backup_dir: Path) -> None:
    rel = path.relative_to(root)
    dest = backup_dir / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description="Re-precifica records/logs con el pricing corregido.")
    ap.add_argument("--root", default="results", help="Directorio raíz a recorrer (default: results)")
    ap.add_argument("--apply", action="store_true", help="Aplica los cambios (default: dry-run)")
    args = ap.parse_args()

    root = (REPO_ROOT / args.root).resolve() if not Path(args.root).is_absolute() else Path(args.root)
    if not root.exists():
        print(f"[ERROR] no existe el directorio raíz: {root}")
        return 1

    dry = not args.apply
    mode = "DRY-RUN (no escribe)" if dry else "APLICANDO CAMBIOS"
    print(f"== reprice_records :: {mode} ==")
    print(f"   raíz: {root}")
    print(f"   pricing verificado: {PRICING_VERIFIED_AT}\n")

    backup_dir = None
    if not dry:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_dir = root.parent / f"_backup_pre_reprice_{stamp}" / root.name
        print(f"   backup en: {backup_dir}\n")

    # --- Records JSON ---
    record_paths = sorted(root.glob("**/records/*.json"))
    rec_summary: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0])  # old, new, n
    rec_changed = 0
    for p in record_paths:
        res = process_record_json(p)
        if not res:
            continue
        old_t = res["old_total"]
        new_t = res["new_total"]
        if old_t == new_t:
            continue
        rec_changed += 1
        agg = rec_summary[res["model"]]
        agg[0] += float(old_t or 0.0)
        agg[1] += float(new_t or 0.0)
        agg[2] += 1
        if not dry:
            backup_file(p, root, backup_dir)  # type: ignore[arg-type]
            p.write_text(json.dumps(res["data"], ensure_ascii=False, indent=2), encoding="utf-8")

    # --- experiment_log.jsonl ---
    log_paths = sorted(root.glob("**/experiment_log.jsonl"))
    log_summary: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0])
    log_changed = 0
    for p in log_paths:
        res = process_experiment_log(p)
        if not res:
            continue
        log_changed += 1
        for m, (o, n, c) in res["per_model"].items():
            agg = log_summary[m]
            agg[0] += o
            agg[1] += n
            agg[2] += c
        if not dry:
            backup_file(p, root, backup_dir)  # type: ignore[arg-type]
            p.write_text("\n".join(res["lines"]) + "\n", encoding="utf-8")

    # --- Reporte ---
    def _print_block(title: str, summary: dict, n_files: int):
        print(f"\n--- {title} ---")
        print(f"   archivos con cambios: {n_files}")
        if not summary:
            print("   (sin cambios)")
            return
        print(f"   {'modelo':<32} {'n':>4} {'old USD':>12} {'new USD':>12} {'Δ USD':>12}")
        tot_o = tot_n = 0.0
        for m in sorted(summary):
            o, n, c = summary[m]
            print(f"   {m:<32} {int(c):>4} {o:>12.5f} {n:>12.5f} {n - o:>12.5f}")
            tot_o += o
            tot_n += n
        print(f"   {'TOTAL':<32} {'':>4} {tot_o:>12.5f} {tot_n:>12.5f} {tot_n - tot_o:>12.5f}")

    _print_block("Records JSON (metadata.usage)", rec_summary, rec_changed)
    _print_block("experiment_log.jsonl", log_summary, log_changed)

    print("\n== Listo. ==")
    if dry:
        print("   Fue DRY-RUN. Para aplicar: agrega --apply (se hará backup antes).")
    else:
        print(f"   Cambios aplicados. Originales respaldados en: {backup_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
