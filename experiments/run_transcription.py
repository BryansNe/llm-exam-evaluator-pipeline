#!/usr/bin/env python
"""
evaluaLLM-core — Etapa 1: TRANSCRIPCIÓN.

Convierte uno o más archivos (PDF/imagen) en texto Markdown + LaTeX
usando un LLM multimodal. Es la etapa 1 del pipeline original — separada
acá para mantener cada etapa en su propio script y poder iterar la
transcripción de forma independiente del análisis técnico.

USO BÁSICO
----------
  # 1) Smoke MOCK sin API
  python experiments/run_transcription.py --mock --run-name smoke_t

  # 2) Real
  python experiments/run_transcription.py \\
      --files data/raw/demo/ID_001/page_003.png \\
              data/raw/demo/ID_001/page_004.png \\
      --transcription-model gemini-2.5-flash \\
      --temperature 1.0 \\
      --run-name demo_transcripciones

PERSISTENCIA
------------
Cada corrida deja su record completo en `results/<run_name>/records/`,
indexado en `index.jsonl` y resumido en `manifest.json` — mismo patrón
que los scripts de análisis (run_experiment_A/B/C.py).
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
from src.models import LLMModel, Prompt, PromptType, Provider              # noqa: E402
from src.pipeline import transcribe                                         # noqa: E402
from src.services.prompt_service import PromptRepository, parse_markdown_prompt  # noqa: E402
from src.store import RunStore                                              # noqa: E402


# =============================================================================
# Carga de prompt
# =============================================================================
def _load_transcription_prompt(prompts_dir: Path, prompt_name: str | None) -> Prompt:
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
            f"Disponibles: {[p.title for p in repo.list_prompts(prompt_type=PromptType.TRANSCRIPTION)]}"
        )

    candidates = repo.list_prompts(prompt_type=PromptType.TRANSCRIPTION)
    if not candidates:
        return _default_transcription_prompt()
    return candidates[0]


def _default_transcription_prompt() -> Prompt:
    return Prompt(
        title="Transcripción default (fallback)",
        type=PromptType.TRANSCRIPTION,
        background=[
            "Eres un asistente especializado en transcribir evaluaciones de matemáticas y física.",
        ],
        instructions=[
            "Transcribe el contenido en Markdown.",
            "Usa LaTeX (entre `$...$` o `$$...$$`) para todas las fórmulas.",
            "Conserva la numeración original de los problemas.",
        ],
    )


# =============================================================================
# CLI
# =============================================================================
def _build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Etapa 1 (TRANSCRIPCIÓN): convierte PDF/imagen → Markdown+LaTeX."
    )
    # Inputs
    p.add_argument("--files", nargs="*", default=[],
                   help="Una o más rutas a PDF/imagen para transcribir.")
    # Modelo y parámetros
    p.add_argument("--transcription-model", default="gemini-2.5-flash",
                   help="model_id del catálogo configs/models.yaml. "
                        "Default Gemini Flash (recomendación de Google para visión).")
    p.add_argument("--temperature", type=float, default=1.0,
                   help="Default 1.0 (recomendado por Google para Gemini en visión).")
    p.add_argument("--max-tokens", type=int, default=10000)
    p.add_argument("--enable-thinking", action="store_true")
    p.add_argument("--reasoning-effort", default="")
    # Modo mock + listado
    p.add_argument("--mock", action="store_true",
                   help="Usa MockTranscriptionStrategy (no llama LLM real).")
    p.add_argument("--list-models", action="store_true")
    # Prompt
    p.add_argument("--prompts-dir", default="prompts")
    p.add_argument("--prompt", default=None,
                   help="Nombre/título del prompt a usar. Si se omite, "
                        "toma el primero TRANSCRIPTION del repo o un default.")
    # Persistencia
    p.add_argument("--results-dir", default="results")
    p.add_argument("--run-name", default=None,
                   help="Nombre de subcarpeta de results/ (default: run_T_YYYYMMDD_HHMMSS).")
    p.add_argument("--no-save", action="store_true")
    return p


def main(argv=None) -> int:
    args = _build_arg_parser().parse_args(argv)
    load_dotenv(REPO_ROOT / ".env")

    if args.list_models:
        for m in load_models_yaml():
            print(f"  {m.provider.value:10s}  {m.model_id}")
        return 0

    # Validación
    if not args.files and not args.mock:
        print("ERROR: pasa --files RUTA1 [RUTA2 ...] o usa --mock para smoke test.")
        return 1

    # Resolución de archivos
    file_paths = []
    for f in args.files:
        p = Path(f)
        if not p.is_absolute():
            p = REPO_ROOT / p
        if not p.exists():
            print(f"ERROR: archivo no existe: {p}")
            return 1
        file_paths.append(p)

    # Modelo + prompt
    if args.mock:
        llm = LLMModel(provider=Provider.OPENAI, model_id="mock-transcribe")
    else:
        llm = get_model(args.transcription_model)

    prompts_dir = (REPO_ROOT / args.prompts_dir) if not Path(args.prompts_dir).is_absolute() else Path(args.prompts_dir)
    prompt_t = _load_transcription_prompt(prompts_dir, args.prompt)

    print(f"[etapa]      TRANSCRIPCIÓN")
    print(f"[modelo]     {llm.model_id}  T={args.temperature}  max_tokens={args.max_tokens}")
    print(f"[prompt]     {prompt_t.title}")
    print(f"[archivos]   {len(file_paths)}")

    # Persistencia
    store_ctx = None
    if not args.no_save:
        run_name = args.run_name or f"run_T_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        results_root = REPO_ROOT / args.results_dir / run_name
        store_ctx = RunStore(
            results_root, sqlite=False,
            manifest={
                "stage": "transcription",
                "files": [str(p) for p in file_paths],
                "transcription_model": args.transcription_model if not args.mock else "mock",
                "temperature": args.temperature,
                "max_tokens": args.max_tokens,
                "mock": args.mock,
                "prompt": prompt_t.title,
            },
        )
        print(f"[persistencia] {results_root}")
    else:
        print("[persistencia] desactivada (--no-save)")

    # Ejecutar
    print(f"\nTranscribiendo {len(file_paths)} archivo(s)...")
    transcription = transcribe(
        files=file_paths,
        llm_model=llm,
        prompt=prompt_t,
        temperature=args.temperature,
        max_tokens=args.max_tokens,
        enable_thinking=args.enable_thinking,
        reasoning_effort=args.reasoning_effort or None,
        use_mock=args.mock,
    )
    print(f"    estado: {transcription.status.value}")
    print(f"    primeros 200 chars:\n      {transcription.raw_response[:200]!r}")

    if store_ctx:
        path = store_ctx.save(transcription, extra={"stage": "transcription"})
        print(f"    guardado: {path.relative_to(REPO_ROOT)}")
        store_ctx.close()

    if transcription.status.value == "failed":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
