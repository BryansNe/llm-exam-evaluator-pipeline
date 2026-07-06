"""
Origen: prompts/services.py
Cambios:
  - se elimina la dependencia de Django ORM (Prompt.objects.create/.filter/.delete).
  - se elimina la dependencia de CustomUser y get_object_or_404.
  - el almacén ahora es un repositorio en memoria + utilidades de carga/escritura
    de archivos.
  - **NUEVO (v3): formato Markdown como primer ciudadano.** PromptRepository.load_dir()
    ahora reconoce archivos `.md` con la siguiente estructura de secciones:

        # Título del prompt
        **Descripción:** texto corto opcional.
        **Tipo:** transcription | technical_analysis | other          (opcional)

        ## BACKGROUND
        ...
        ## CONTEXTO
        ...
        ## INSTRUCCIONES
        ...
        ## SCHEMA DE SALIDA (XML|JSON)
        ...
        ## EJEMPLOS DE OUTPUT
        ...
        ## INPUTS DEFINIDOS
        * **identifier (type):** descripción
        ...

    Las secciones son case-insensitive y aceptan variaciones de tildes
    (BACKGROUND, CONTEXTO, INSTRUCCIONES son obligatorias; el resto es opcional).
    El tipo se infiere del nombre del archivo si no está declarado:
      - transcription_*.md / *transcripcion*.md → transcription
      - analisis*.md / *analysis*.md            → technical_analysis
      - cualquier otro                          → other

  - YAML/JSON siguen siendo soportados por compatibilidad.

  - Se omite intencionalmente la migración de prompts type='feedback': los
    archivos generadores de retroalimentación al estudiante NO se migran.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import yaml

from ..models import OutputFormat, Prompt, PromptType


# =============================================================================
# Parser Markdown → Prompt
# =============================================================================
# Mapa de variantes de cabeceras (case-insensitive, sin tildes) → clave canónica.
_SECTION_ALIASES = {
    "background": "background",
    "contexto": "context",
    "context": "context",
    "instrucciones": "instructions",
    "instructions": "instructions",
    "schema de salida": "output_schema",
    "schema de salida (xml)": "output_schema",
    "schema de salida (json)": "output_schema",
    "output schema": "output_schema",
    "salida": "output_schema",
    "ejemplos de output": "output_examples",
    "ejemplos": "output_examples",
    "output examples": "output_examples",
    "inputs definidos": "inputs",
    "inputs": "inputs",
    "input": "inputs",
    "entradas": "inputs",
}

# Patrón de bullet "* **identifier (type):** descripción"
_INPUT_BULLET = re.compile(
    r"^\s*[\*\-]\s*\*\*([^()]+?)\s*\(([^)]+)\)\:?\*\*\s*(.+?)\s*$",
    re.MULTILINE,
)


def _normalize_header(text: str) -> str:
    """Quita acentos, baja a minúsculas, colapsa espacios. Para matchear cabeceras."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().strip()
    text = re.sub(r"\s+", " ", text)
    return text


def _split_sections(md_text: str) -> Dict[str, Any]:
    """
    Devuelve un dict con:
      - 'title': str (primer H1 encontrado)
      - 'description': str (línea '**Descripción:** ...' después del título)
      - 'type_hint': str|None (línea '**Tipo:** ...')
      - 'sections': dict[canonical_name -> raw_text_block]
    """
    title = ""
    description = ""
    type_hint: Optional[str] = None
    sections: Dict[str, List[str]] = {}

    current: Optional[str] = None
    buffer: List[str] = []

    def flush():
        if current is None:
            return
        sections.setdefault(current, []).extend(buffer)

    lines = md_text.splitlines()
    for line in lines:
        # H1 → título (solo el primero)
        m_h1 = re.match(r"^#\s+(.+?)\s*$", line)
        if m_h1 and not title:
            title = m_h1.group(1).strip()
            continue

        # H2 → nueva sección
        m_h2 = re.match(r"^##\s+(.+?)\s*$", line)
        if m_h2:
            flush()
            buffer = []
            header_norm = _normalize_header(m_h2.group(1))
            current = _SECTION_ALIASES.get(header_norm)
            if current is None:
                # Header desconocido → ignorar la sección, pero seguir parseando
                current = f"_unknown:{header_norm}"
            continue

        # Antes de la primera H2: buscar **Descripción:** y **Tipo:**
        if current is None:
            m_desc = re.match(r"^\s*\*\*Descripci[oó]n\:?\*\*\s*(.+?)\s*$", line)
            if m_desc:
                description = m_desc.group(1).strip()
                continue
            m_type = re.match(r"^\s*\*\*Tipo\:?\*\*\s*([a-zA-Z_]+)\s*$", line)
            if m_type:
                type_hint = m_type.group(1).strip().lower()
                continue
            # Otras líneas antes de cualquier H2 se ignoran
            continue

        # Dentro de una sección: acumular
        buffer.append(line)

    flush()

    # Convierte cada sección a texto único (preserva separación de líneas)
    sections_text = {k: "\n".join(v).strip() for k, v in sections.items()}

    return {
        "title": title,
        "description": description,
        "type_hint": type_hint,
        "sections": sections_text,
    }


def _split_into_bullets(text: str) -> List[str]:
    """
    Convierte un bloque markdown con bullets/líneas en una lista de strings,
    preservando el contenido sin el marcador (*, -, número.). Si el bloque
    no tiene bullets, devuelve una lista con un solo elemento (el texto entero).
    """
    if not text.strip():
        return []
    # ¿Tiene bullets?
    bullet_lines = re.findall(r"(?m)^[ \t]*(?:[\*\-]|\d+\.)\s+(.+)$", text)
    if bullet_lines:
        return [b.strip() for b in bullet_lines if b.strip()]
    # Si no, una sola entrada con el texto completo (sin recortar saltos internos)
    return [text.strip()]


def _detect_output_format(output_schema_text: str) -> OutputFormat:
    """Heurística: si el bloque menciona JSON o llaves, es JSON; si no, XML."""
    if not output_schema_text:
        return OutputFormat.XML
    lower = output_schema_text.lower()
    if "json" in lower or re.search(r"\{[^{}]*\}", output_schema_text):
        return OutputFormat.JSON
    return OutputFormat.XML


def _parse_inputs_block(text: str) -> List[Dict[str, Any]]:
    """
    Extrae la sección INPUTS DEFINIDOS. Formato esperado por línea:

        * **identifier (type):** descripción.

    Devuelve una lista de dicts con keys: identifier, type, description.
    Tipos reconocidos: image, document, text, audio.
    """
    result: List[Dict[str, Any]] = []
    if not text.strip():
        return result
    for m in _INPUT_BULLET.finditer(text):
        ident = m.group(1).strip()
        type_str = m.group(2).strip().lower()
        desc = m.group(3).strip()
        # Heurística de mapeo a tipos canónicos
        if any(k in type_str for k in ("image", "imagen", "img", "jpg", "png")):
            type_canon = "image"
        elif any(k in type_str for k in ("audio", "wav", "mp3")):
            type_canon = "audio"
        elif any(k in type_str for k in ("text", "texto", "string", "str")):
            type_canon = "text"
        else:
            type_canon = "document"  # PDFs, MD, TXT, etc.
        result.append({
            "identifier": ident,
            "type": type_canon,
            "description": desc,
            "is_optional": False,
        })
    return result


def _infer_type_from_filename(stem: str) -> PromptType:
    s = _normalize_header(stem)
    if "transcrip" in s or s.startswith("transcription"):
        return PromptType.TRANSCRIPTION
    if "analisis" in s or "analysis" in s or "tecnic" in s or "technical" in s:
        return PromptType.TECHNICAL_ANALYSIS
    return PromptType.OTHER


def _resolve_type(type_hint: Optional[str], filename_stem: str, title: str = "") -> PromptType:
    """
    Prioridad:
      1. '**Tipo:** ...' explícito en el cuerpo del .md
      2. Patrones en el nombre del archivo
      3. Patrones en el título H1 (cubre prompts donde el título describe el rol)
      4. Default: OTHER
    """
    if type_hint:
        try:
            return PromptType(type_hint)
        except ValueError:
            pass
    inferred = _infer_type_from_filename(filename_stem)
    if inferred != PromptType.OTHER:
        return inferred
    if title:
        return _infer_type_from_filename(title)
    return PromptType.OTHER


def parse_markdown_prompt(md_text: str, *, filename: str = "") -> Prompt:
    """
    Convierte un texto Markdown (en el formato del proyecto) en un objeto Prompt.

    Args:
        md_text:  contenido del archivo .md.
        filename: nombre del archivo (sin path). Se usa para inferir el tipo
                  cuando no hay '**Tipo:**' en el cuerpo.
    """
    parsed = _split_sections(md_text)
    sections = parsed["sections"]

    title = parsed["title"] or Path(filename).stem.replace("_", " ").title() or "Untitled"
    description = parsed["description"] or None
    ptype = _resolve_type(parsed["type_hint"], Path(filename).stem, title=title)

    background = _split_into_bullets(sections.get("background", ""))
    context = _split_into_bullets(sections.get("context", ""))
    instructions = _split_into_bullets(sections.get("instructions", ""))

    output_schema_text = sections.get("output_schema", "")
    output_format = _detect_output_format(output_schema_text)
    # El esquema completo va a output_instructions (una entrada con todo el bloque)
    output_instructions = [output_schema_text] if output_schema_text else []

    output_examples_text = sections.get("output_examples", "")
    output_examples: List[Any] = [output_examples_text] if output_examples_text else []

    inputs = _parse_inputs_block(sections.get("inputs", ""))

    return Prompt(
        title=title,
        description=description,
        type=ptype,
        background=background,
        context=context,
        instructions=instructions,
        output_format=output_format,
        output_instructions=output_instructions,
        output_examples=output_examples,
        inputs=inputs,
        outputs=[],  # los outputs reales viven dentro del bloque XML/JSON del schema
        is_public=True,
    )


# =============================================================================
# Repositorio
# =============================================================================
class PromptRepository:
    """
    Repositorio en memoria de prompts. Soporta carga desde:
      - .md  → parser Markdown (formato proyecto evaluaLLM)
      - .yaml/.yml → estructura directa de Prompt
      - .json → estructura directa de Prompt
    """

    def __init__(self) -> None:
        self._prompts: Dict[int, Prompt] = {}
        self._next_id: int = 1

    # --- Búsqueda ---
    def list_prompts(
        self,
        search: Optional[str] = None,
        prompt_type: Optional[PromptType] = None,
        only_public: bool = False,
        skip_feedback: bool = True,
    ) -> List[Prompt]:
        results: List[Prompt] = []
        # Coerciona string → enum
        if isinstance(prompt_type, str):
            try:
                prompt_type = PromptType(prompt_type)
            except ValueError:
                prompt_type = None
        for p in self._prompts.values():
            if skip_feedback and p.type == PromptType.FEEDBACK:
                continue
            if only_public and not p.is_public:
                continue
            if prompt_type and p.type != prompt_type:
                continue
            if search:
                q = search.lower()
                hay = (q in (p.title or "").lower()) or (q in (p.description or "").lower())
                if not hay:
                    continue
            results.append(p)
        return results

    def get_prompt(self, prompt_id: int) -> Prompt:
        if prompt_id not in self._prompts:
            raise KeyError(f"Prompt {prompt_id} not found")
        return self._prompts[prompt_id]

    def get_by_title(self, title: str) -> Optional[Prompt]:
        for p in self._prompts.values():
            if p.title == title:
                return p
        return None

    # --- Mutación ---
    def add(self, prompt: Prompt) -> Prompt:
        if prompt.id is None:
            prompt.id = self._next_id
            self._next_id += 1
        else:
            self._next_id = max(self._next_id, prompt.id + 1)
        self._prompts[prompt.id] = prompt
        return prompt

    def remove(self, prompt_id: int) -> None:
        self._prompts.pop(prompt_id, None)

    # --- Carga / escritura desde archivos ---
    def load_dir(self, directory: Path | str, *, skip_feedback: bool = True) -> int:
        """
        Carga todos los archivos .md/.yaml/.yml/.json bajo `directory` como prompts.
        Devuelve el número de prompts cargados (después de filtros).
        """
        directory = Path(directory)
        if not directory.exists():
            return 0

        loaded = 0
        for path in sorted(directory.iterdir()):
            # Convención: README.md es documentación, no un prompt.
            if path.name.lower() == "readme.md":
                continue
            suffix = path.suffix.lower()
            try:
                if suffix == ".md":
                    md_text = path.read_text(encoding="utf-8")
                    prompt = parse_markdown_prompt(md_text, filename=path.name)
                elif suffix in (".yaml", ".yml"):
                    with path.open("r", encoding="utf-8") as fh:
                        data = yaml.safe_load(fh)
                    if not isinstance(data, dict):
                        continue
                    prompt = Prompt(**data)
                elif suffix == ".json":
                    with path.open("r", encoding="utf-8") as fh:
                        data = json.load(fh)
                    if not isinstance(data, dict):
                        continue
                    prompt = Prompt(**data)
                else:
                    continue
            except Exception as e:
                print(f"[prompt_service] Skipping {path.name}: {e}")
                continue

            if skip_feedback and prompt.type == PromptType.FEEDBACK:
                continue

            self.add(prompt)
            loaded += 1
        return loaded

    def export_to_yaml(self, prompt: Prompt, path: Path | str) -> Path:
        path = Path(path)
        with path.open("w", encoding="utf-8") as fh:
            yaml.safe_dump(prompt.model_dump(mode="json"), fh, allow_unicode=True, sort_keys=False)
        return path
