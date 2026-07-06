#!/usr/bin/env python
"""
evaluaLLM-core — Escenario B — Análisis técnico solo con transcripción (sin imágenes)

INPUT al LLM:
  - Transcripción ya validada (texto, con diagramas explicados con palabras
    en el momento de transcribir) → --transcription-text
  - Rúbrica (opcional)            → --rubric
  - Pauta (opcional)              → --guidelines

NO se le pasan imágenes al LLM. Es la línea base: el modelo ve solo texto.
Es **solo análisis técnico** — para transcribir, usar `run_transcription.py`.

USO BÁSICO
----------
  python experiments/run_experiment_B.py \\
      --transcription-text data/transcripciones/demo/ID_001.md \\
      --rubric data/pautas/demo/rubrica.md \\
      --guidelines data/pautas/demo/pauta.md \\
      --analysis-model claude-haiku-4-5-20251001 \\
      --temperature 0.7 \\
      --run-name demo_B \\
      --transcription-id demo_ID_001 \\
      --asignatura demo \\
      --tipo-evaluacion demo
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

try:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    sys.stderr.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
except Exception:
    pass

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from src.configs import get_model, load_models_yaml                       # noqa: E402
from src.experiment_log import ExperimentLogger, build_log_entry           # noqa: E402
from src.models import Prompt, PromptType                                  # noqa: E402
from src.pipeline import analyze                                            # noqa: E402
from src.services.prompt_service import PromptRepository, parse_markdown_prompt  # noqa: E402
from src.store import RunStore                                              # noqa: E402


SCENARIO = "B"


# =============================================================================
# Carga de prompt
# =============================================================================
def _load_analysis_prompt(prompts_dir: Path, prompt_name: str | None) -> Prompt:
    repo = PromptRepository()
    repo.load_dir(prompts_dir)

    if prompt_name:
        p = repo.get_by_title(prompt_name)
        if p is not None:
            return p
        for candidate in (
            prompts_dir / f"{prompt_name}.md",
            prompts_dir / f"{prompt_name}",
            prompts_dir / prompt_name,
        ):
            if candidate.exists():
                return parse_markdown_prompt(
                    candidate.read_text(encoding="utf-8"),
                    filename=candidate.name,
                )
        raise SystemExit(
            f"[prompts] No encontré prompt {prompt_name!r}. "
            f"Disponibles: {[p.title for p in repo.list_prompts(prompt_type=PromptType.TECHNICAL_ANALYSIS)]}"
        )

    candidates = repo.list_prompts(prompt_type=PromptType.TECHNICAL_ANALYSIS)
    if not candidates:
        raise SystemExit(f"[prompts] No hay prompts technical_analysis en {prompts_dir}.")
    return candidates[0]


# =============================================================================
# CLI
# =============================================================================
def _build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=f"Escenario {SCENARIO}: análisis técnico solo con transcripción (sin imágenes)."
    )
    # Inputs
    p.add_argument("--transcription-text", required=False, default=None,
                   help="Ruta a un .md/.txt con la transcripción ya validada.")
    p.add_argument("--rubric", default=None, help="Ruta a la rúbrica (PDF/MD/TXT).")
    p.add_argument("--guidelines", default=None, help="Ruta a la pauta (PDF/MD/TXT).")
    # Modelo y parámetros
    p.add_argument("--analysis-model", default="claude-haiku-4-5-20251001",
                   help="model_id del catálogo configs/models.yaml.")
    p.add_argument("--temperature", type=float, default=1.0)
    p.add_argument("--max-tokens", type=int, default=4000)
    p.add_argument("--enable-thinking", action="store_true")
    p.add_argument("--reasoning-effort", default="")
    # Prompt
    p.add_argument("--prompts-dir", default="prompts")
    p.add_argument("--prompt", default=None,
                   help="Título o nombre de archivo del prompt a usar. "
                        "Si se omite, toma el primero TECHNICAL_ANALYSIS de la carpeta.")
    p.add_argument("--list-models", action="store_true")
    # Persistencia
    p.add_argument("--results-dir", default="results")
    p.add_argument("--run-name", default=None)
    p.add_argument("--no-save", action="store_true")
    # Contexto experimental para el log JSONL
    p.add_argument("--experiment-id", default=None)
    p.add_argument("--transcription-id", default=None)
    p.add_argument("--asignatura", default=None)
    p.add_argument("--tipo-evaluacion", default=None)
    p.add_argument("--no-experiment-log", action="store_true")
    return p


def main(argv=None) -> int:
    args = _build_arg_parser().parse_args(argv)
    load_dotenv(REPO_ROOT / ".env")

    if args.list_models:
        for m in load_models_yaml():
            print(f"  {m.provider.value:10s}  {m.model_id}")
        return 0

    if not args.transcription_text:
        print("ERROR: --transcription-text es obligatorio en Escenario B.")
        return 1
    if not (args.rubric or args.guidelines):
        print("ERROR: pasa al menos --rubric o --guidelines.")
        return 1

    text_path = Path(args.transcription_text)
    if not text_path.is_absolute():
        text_path = REPO_ROOT / text_path
    if not text_path.exists():
        print(f"ERROR: transcripción no existe: {text_path}")
        return 1

    # Resolver rúbrica y pauta como Path (evita el fallback silencioso de
    # analysis_service que renombra a "rubric.txt" y trata el string como
    # contenido cuando Path(...).exists() devuelve False — p.ej. mojibake en
    # nombres con tildes en Windows).
    rubric_path = None
    if args.rubric:
        rp = Path(args.rubric)
        if not rp.is_absolute():
            rp = REPO_ROOT / rp
        if not rp.exists():
            print(f"ERROR: rúbrica no existe: {rp}")
            return 1
        rubric_path = rp

    guidelines_path = None
    if args.guidelines:
        gp = Path(args.guidelines)
        if not gp.is_absolute():
            gp = REPO_ROOT / gp
        if not gp.exists():
            print(f"ERROR: pauta no existe: {gp}")
            return 1
        guidelines_path = gp

    llm_a = get_model(args.analysis_model)
    prompts_dir = (REPO_ROOT / args.prompts_dir) if not Path(args.prompts_dir).is_absolute() else Path(args.prompts_dir)
    prompt_a = _load_analysis_prompt(prompts_dir, args.prompt)

    print(f"[escenario]  {SCENARIO}")
    print(f"[modelo]     {llm_a.model_id}  T={args.temperature}  max_tokens={args.max_tokens}")
    print(f"[prompt]     {prompt_a.title}")

    store_ctx = None
    if not args.no_save:
        run_name = args.run_name or f"run_B_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        results_root = REPO_ROOT / args.results_dir / run_name
        store_ctx = RunStore(
            results_root, sqlite=False,
            manifest={
                "scenario": SCENARIO,
                "transcription_text": str(text_path),
                "rubric": str(rubric_path) if rubric_path else None,
                "guidelines": str(guidelines_path) if guidelines_path else None,
                "analysis_model": args.analysis_model,
                "temperature": args.temperature,
                "max_tokens": args.max_tokens,
                "prompt": prompt_a.title,
            },
        )
        print(f"[persistencia] {results_root}")
    else:
        print("[persistencia] desactivada (--no-save)")

    transcription_text = text_path.read_text(encoding="utf-8")
    print(f"\nAnalizando ({len(transcription_text)} chars de transcripción)...")
    analysis = analyze(
        llm_model=llm_a,
        base_prompt=prompt_a,
        target_text=transcription_text,
        rubric=rubric_path,
        guidelines=guidelines_path,
        temperature=args.temperature,
        max_tokens=args.max_tokens,
        enable_thinking=args.enable_thinking,
        reasoning_effort=args.reasoning_effort,
    )
    print(f"    estado: {analysis.status.value}")

    analysis_path = None
    if store_ctx:
        analysis_path = store_ctx.save(analysis, extra={"stage": "technical_analysis", "scenario": SCENARIO})
        print(f"    guardado: {analysis_path.relative_to(REPO_ROOT)}")

    try:
        from src.scoring import TotalScoreExtractor
        score = TotalScoreExtractor(scale=(0.0, 100.0)).extract_from_record(analysis)
        if score is not None:
            print(f"    puntaje extraído: {score:.2f} / 100")
        else:
            print("    puntaje no detectado.")
    except Exception as e:
        print(f"    [scoring fallido: {e}]")

    if store_ctx and not args.no_experiment_log:
        try:
            run_root = store_ctx.root
            exp_id = args.experiment_id or f"{run_root.name}_run_{analysis.id or '0001'}"
            raw_rel = analysis_path.relative_to(run_root) if analysis_path else None
            entry = build_log_entry(
                analysis_record=analysis,
                experiment_id=exp_id,
                raw_output_path=str(raw_rel) if raw_rel else None,
                extra_fields={
                    "scenario": SCENARIO,
                    "rubric_included": bool(args.rubric),
                    "pauta_included": bool(args.guidelines),
                    "images_attached": 0,
                    "transcription_id": args.transcription_id,
                    "asignatura": args.asignatura,
                    "tipo_evaluacion": args.tipo_evaluacion,
                },
            )
            log_path = ExperimentLogger(run_root).append(entry)
            print(f"    [experiment_log] +1 línea → {log_path.relative_to(REPO_ROOT)}")
        except Exception as e:
            print(f"    [experiment_log fallido: {e}]")

    print("\n--- ANÁLISIS TÉCNICO ---")
    print(analysis.raw_response)

    if store_ctx:
        store_ctx.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
