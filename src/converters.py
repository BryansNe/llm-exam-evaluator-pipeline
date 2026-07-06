"""
src/converters.py
=================
Conversión asistida de archivos a Markdown.

¿Por qué Markdown y no PDF?
---------------------------
El pipeline de análisis técnico funciona con cualquiera de los dos formatos
(rubric/guidelines aceptan PDF, MD o TXT). En la práctica, **Markdown es
preferible** por estas razones:

1. **Estructura preservada**: tablas, listas anidadas, énfasis tipográfico
   y jerarquía de criterios sobreviven al pasarse al LLM. El extractor de
   PDFs (pypdf) entrega texto plano con saltos de línea arbitrarios y
   pierde el formato de las tablas (criterio | nivel | puntaje).
2. **Tokens más eficientes**: el Markdown bien escrito ahorra ~20-40% de
   tokens vs el dump crudo de un PDF (que suele incluir headers/footers
   repetidos en cada página, números de página, etc.).
3. **Reproducibilidad**: el archivo .md es human-readable y diff-able. Si
   se ajusta una rúbrica, el cambio se ve en `git diff`. Un PDF binario no.
4. **Evita ambigüedad de extracción**: el LLM tiene que invertir esfuerzo
   en re-estructurar el PDF antes de razonar. Si le entregamos Markdown
   limpio, ese esfuerzo se ahorra.

**Cuándo usar PDF directamente:**
- Cuando la rúbrica contiene diagramas/imágenes que aportan contexto.
- Cuando es un experimento explícito sobre la robustez del LLM frente a
  inputs mal formateados.

API
---
* ``pdf_to_markdown(pdf_path, llm_model, ...)``: pasa el PDF a un LLM
  multimodal/de visión (Gemini, GPT-4o, Claude) con un prompt optimizado
  para producir Markdown limpio. Recomendado para PDFs con tablas o
  layouts complejos.

* ``pdf_to_markdown_pypdf(pdf_path)``: extracción directa con pypdf, sin
  LLM. Rápida y gratuita, pero pierde formato. Útil como fallback o para
  PDFs muy simples (texto corrido).

* ``convert_dir(src_dir, out_dir, llm_model)``: procesa por lotes una
  carpeta entera (`data/pautas/*.pdf` → `data/pautas/*.md`).

Uso típico
----------
    from src.configs import get_model
    from src.converters import pdf_to_markdown

    llm = get_model("gemini-2.5-flash")        # multimodal
    md_text = pdf_to_markdown(
        "data/pautas/rubrica_alg1.pdf",
        llm_model=llm,
    )
    open("data/pautas/rubrica_alg1.md", "w", encoding="utf-8").write(md_text)
"""
from __future__ import annotations

import base64
import mimetypes
from pathlib import Path
from typing import List, Optional, Union

from .files import extract_text_from_file
from .models import LLMModel, Prompt, PromptType


# Prompt optimizado para conversión rúbrica/pauta → Markdown.
DEFAULT_RUBRIC_TO_MD_PROMPT = Prompt(
    title="Conversión PDF a Markdown (rúbrica/pauta)",
    type=PromptType.OTHER,
    background=[
        "Eres un asistente que convierte rúbricas y pautas de corrección "
        "académicas en Markdown limpio y bien estructurado, preservando "
        "la organización original.",
    ],
    instructions=[
        "Convierte el contenido del documento a Markdown.",
        "Si hay tablas (criterio × nivel de logro), reprodúcelas usando "
        "sintaxis de tablas Markdown (`| col1 | col2 |`).",
        "Usa headers (`#`, `##`, `###`) para reflejar la jerarquía de "
        "secciones, criterios y subcriterios.",
        "Si hay listas de criterios o niveles de logro, usa listas con "
        "viñetas (`-`) o numeradas (`1.`) según corresponda.",
        "Conserva las fórmulas matemáticas en LaTeX (entre `$` o `$$`).",
        "Reemplaza cualquier figura, diagrama o imagen con un marcador en este formato: "
        " `![Figura X - Breve descripción en español]`. Asegúrate de que la descripción sea "
        "concisa y explique el contenido visual relevante para la evaluación.",
        "NO inventes contenido que no esté en el documento original.",
        "NO incluyas comentarios meta (no expliques qué hiciste, solo "
        "entrega el Markdown).",
    ],
    output_format=__import__("src.models", fromlist=["OutputFormat"]).OutputFormat.XML,
    output_instructions=[
        "Envuelve la conversión en <markdown>...</markdown>. NO uses code fences "
        "dentro del tag (escribe el Markdown directamente).",
    ],
    outputs=[],
)


def _encode_image(path: Path) -> str:
    with open(path, "rb") as fh:
        return base64.b64encode(fh.read()).decode("utf-8")


def pdf_to_markdown(
    pdf_path: Union[str, Path],
    llm_model: LLMModel,
    *,
    prompt: Optional[Prompt] = None,
    temperature: float = 0.1,
    max_tokens: int = 8000,
    api_key: Optional[str] = None,
) -> str:
    """
    Convierte un PDF a Markdown usando un LLM multimodal.

    El PDF se envía al modelo como imagen embebida (base64). El prompt por
    defecto está optimizado para rúbricas/pautas académicas; pasa tu propio
    `prompt: Prompt` si quieres un comportamiento distinto.

    Devuelve el contenido extraído entre etiquetas <markdown>...</markdown>;
    si el LLM no respeta el formato, devuelve la respuesta cruda.
    """
    from langchain_core.messages import HumanMessage, SystemMessage
    from .llm_factory import create_llm

    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        raise FileNotFoundError(pdf_path)

    actual_prompt = prompt or DEFAULT_RUBRIC_TO_MD_PROMPT

    llm = create_llm(
        llm_model=llm_model,
        temperature=temperature,
        max_tokens=max_tokens,
        api_key=api_key,
    )

    # Construye system prompt
    system_parts: List[str] = []
    if actual_prompt.background:
        system_parts.append("<background>\n" + "\n".join(actual_prompt.background) + "\n</background>")
    if actual_prompt.instructions:
        system_parts.append("<instructions>\n" + "\n".join(f"- {i}" for i in actual_prompt.instructions) + "\n</instructions>")
    if actual_prompt.output_instructions:
        system_parts.append("<output_instructions>\n" + "\n".join(actual_prompt.output_instructions) + "\n</output_instructions>")
    system_prompt = "\n\n".join(system_parts)

    # Construye contenido multimodal
    mime, _ = mimetypes.guess_type(pdf_path)
    if not mime:
        mime = "application/pdf"
    b64 = _encode_image(pdf_path)
    user_content = [
        {"type": "text", "text": f"Convierte el siguiente documento ({pdf_path.name}) a Markdown:"},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
    ]

    response = llm.invoke([
        SystemMessage(content=system_prompt),
        HumanMessage(content=user_content),  # type: ignore[arg-type]
    ])

    # Extrae texto plano de la respuesta
    content = response.content
    if isinstance(content, list):
        text_parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                text_parts.append(block.get("text", ""))
            elif isinstance(block, str):
                text_parts.append(block)
        content = "".join(text_parts)
    text = str(content)

    # Si vino envuelto en <markdown>...</markdown>, desenvolverlo
    import re
    m = re.search(r"<markdown>(.*?)</markdown>", text, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return text.strip()


def pdf_to_markdown_pypdf(pdf_path: Union[str, Path]) -> str:
    """
    Conversión LITE: usa pypdf para extraer texto plano. Pierde formato de
    tablas y estructura compleja, pero no requiere LLM ni gasta tokens.
    Útil para PDFs simples (texto corrido) o como fallback.
    """
    return extract_text_from_file(pdf_path)


def convert_dir(
    src_dir: Union[str, Path],
    out_dir: Union[str, Path],
    llm_model: LLMModel,
    *,
    pattern: str = "*.pdf",
    overwrite: bool = False,
    api_key: Optional[str] = None,
) -> List[Path]:
    """
    Convierte por lotes todos los archivos que matcheen `pattern` en
    `src_dir` y guarda los .md correspondientes en `out_dir`.

    Devuelve la lista de archivos .md generados.
    """
    src_dir = Path(src_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    generated: List[Path] = []
    for pdf in sorted(src_dir.glob(pattern)):
        out = out_dir / (pdf.stem + ".md")
        if out.exists() and not overwrite:
            print(f"[converters] skip (existe): {out.name}")
            continue
        print(f"[converters] convirtiendo {pdf.name} → {out.name}...")
        try:
            md = pdf_to_markdown(pdf, llm_model=llm_model, api_key=api_key)
            out.write_text(md, encoding="utf-8")
            generated.append(out)
        except Exception as e:
            print(f"[converters] FAIL {pdf.name}: {e}")
    return generated


__all__ = [
    "DEFAULT_RUBRIC_TO_MD_PROMPT",
    "pdf_to_markdown",
    "pdf_to_markdown_pypdf",
    "convert_dir",
]
