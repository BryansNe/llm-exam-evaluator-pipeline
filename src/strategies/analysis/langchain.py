"""
Origen: utils/strategies/analysis/langchain.py
Cambios:
  - imports relativos
  - Prompt importado desde src/models.py (sin Django)
  - soporta `images: List[Path]` opcional en `generate_analysis` para los
    Escenarios A y C. Cuando se proveen imágenes, el HumanMessage se construye
    como contenido multimodal (lista con bloques `text` + `image_url` base64) —
    mismo patrón que la estrategia de transcripción.
Lógica intacta. El bloque grande comentado del parsing por tags se conserva a
propósito para poder investigar respuestas raw del LLM.
"""
import base64
import mimetypes
import time
import re
from pathlib import Path
from typing import List, Optional, Union

from langchain_core.messages import SystemMessage, HumanMessage
from langchain_core.language_models.chat_models import BaseChatModel

from .base import AnalysisStrategy
from .schemas import AnalysisInputs, AnalysisResult
from ...usage_normalizer import normalize_usage
from ...pricing import compute_cost
from ...models import Prompt


def _enrich_usage_with_cost(usage_data: dict) -> dict:
    """
    Calcula el desglose de costo USD usando src.pricing y lo agrega a
    `usage_data` (in-place style, también devuelve el dict por comodidad).
    Hace que el bloque `metadata.usage` del record JSON ya traiga los costos
    sin tener que recalcular en notebook.
    """
    breakdown = compute_cost(
        usage_data.get("model", "unknown"),
        input_tokens=usage_data.get("input_tokens", 0),
        output_tokens=usage_data.get("output_tokens", 0),
        reasoning_tokens=usage_data.get("reasoning_tokens", 0),
        cache_read_tokens=usage_data.get("cache_read_tokens", 0),
        cache_creation_tokens=usage_data.get("cache_creation_tokens", 0),
    )
    usage_data.update(breakdown)
    # Alias legacy: cost_usd = cost_total_usd (0.0 si modelo desconocido)
    usage_data["cost_usd"] = breakdown["cost_total_usd"] or 0.0
    return usage_data

class LangChainAnalysisStrategy(AnalysisStrategy):
    """
    Standard implementation using LangChain Chat Models.
    Constructs prompt by combining Base Prompt configuration with Analysis Inputs.
    """


    def preview_prompt(
        self,
        inputs: AnalysisInputs,
        base_prompt: Prompt
    ) -> dict:
        system_prompt, user_content = self._construct_prompt_content(inputs, base_prompt)
        return {
            "system": system_prompt,
            "user": user_content
        }

    def generate_analysis(
        self,
        inputs: AnalysisInputs,
        llm: BaseChatModel,
        base_prompt: Prompt,
        temperature: float = 0.7,
        max_tokens: int = 4000,
        images: Optional[List[Union[str, Path]]] = None,
    ) -> AnalysisResult:

        start_time = time.time()

        system_prompt, user_content = self._construct_prompt_content(inputs, base_prompt)

        # 3. Invoke LLM
        # Si hay imágenes adjuntas (Escenarios A y C), construir HumanMessage
        # multimodal: bloque de texto + N bloques image_url base64.
        human_payload = self._build_human_payload(user_content, images)
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=human_payload),  # pyright: ignore[reportArgumentType]
        ]

        try:
            # Override temperature if supported (most chat models support it in init, but bind is safer if available)
            # Assuming llm is already configured or we rely on bind
            # Simple invoke for now
            response = llm.invoke(messages)
            content = response.content

            # Normalize content if list (Anthropic/Gemini/Multi-modal style)
            if isinstance(content, list):
                text_parts = []
                for block in content:
                    if isinstance(block, dict) and block.get('type') == 'text':
                        text_parts.append(block.get('text', ''))
                    elif isinstance(block, str):
                        text_parts.append(block)
                content = "".join(text_parts)

            # Extract normalized usage
            latency_ms = int((time.time() - start_time) * 1000)
            usage_data = normalize_usage(response)
            usage_data['latency_ms'] = latency_ms
            usage_data = _enrich_usage_with_cost(usage_data)

            # Parse Content based on Prompt Schema
            final_content = content
            # if base_prompt.outputs:
            #     # Attempt to extract content within defined tags
            #     parsed_parts = []
            #     found_any = False
            #
            #     for output_def in base_prompt.outputs:
            #         tag = output_def.get("name")
            #         if tag:
            #             # Regex to find <tag>...</tag> (Dotall to match newlines)
            #             pattern = f"<{tag}>(.*?)</{tag}>"
            #             matches = re.findall(pattern, str(content), re.DOTALL)
            #             if matches:
            #                 found_any = True
            #                 parsed_parts.extend(matches)
            #
            #     if found_any:
            #         final_content = "\n\n".join(parsed_parts).strip()
            return AnalysisResult(
                analysis_text=str(final_content),
                usage=usage_data,
                success=True
            )

        except Exception as e:
            return AnalysisResult(
                analysis_text="",
                usage={'latency': 0},
                success=False,
                error_message=str(e)
            )

    async def agenerate_analysis(
        self,
        inputs: AnalysisInputs,
        llm: BaseChatModel,
        base_prompt: Prompt,
        temperature: float = 0.7,
        max_tokens: int = 4000,
        images: Optional[List[Union[str, Path]]] = None,
    ) -> AnalysisResult:
        """
        Async version of generate_analysis.
        """
        start_time = time.time()

        system_prompt, user_content = self._construct_prompt_content(inputs, base_prompt)

        human_payload = self._build_human_payload(user_content, images)
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=human_payload),  # pyright: ignore[reportArgumentType]
        ]

        try:
            # Async Invoke
            response = await llm.ainvoke(messages)
            content = response.content

            # Normalize content
            if isinstance(content, list):
                text_parts = []
                for block in content:
                    if isinstance(block, dict) and block.get('type') == 'text':
                        text_parts.append(block.get('text', ''))
                    elif isinstance(block, str):
                        text_parts.append(block)
                content = "".join(text_parts)

            latency_ms = int((time.time() - start_time) * 1000)
            usage_data = normalize_usage(response)
            usage_data['latency_ms'] = latency_ms
            usage_data = _enrich_usage_with_cost(usage_data)

            # Parse Content
            final_content = content
            # if base_prompt.outputs:
            #     parsed_parts = []
            #     found_any = False
            #
            #     for output_def in base_prompt.outputs:
            #         tag = output_def.get("name")
            #         if tag:
            #             pattern = f"<{tag}>(.*?)</{tag}>"
            #             matches = re.findall(pattern, str(content), re.DOTALL)
            #             if matches:
            #                 found_any = True
            #                 parsed_parts.extend(matches)
            #
            #     if found_any:
            #         final_content = "\n\n".join(parsed_parts).strip()

            return AnalysisResult(
                analysis_text=str(final_content),
                usage=usage_data,
                success=True
            )

        except Exception as e:
            return AnalysisResult(
                analysis_text="",
                usage={'latency': 0},
                success=False,
                error_message=str(e)
            )

    def _construct_prompt_content(self, inputs: AnalysisInputs, base_prompt: Prompt):
        # 1. Construct System Prompt using XML Structure
        system_content_parts = []

        if base_prompt.background:
            system_content_parts.append("<background>")
            system_content_parts.extend(base_prompt.background)
            system_content_parts.append("</background>")

        if base_prompt.context:
            system_content_parts.append("\n<context>")
            system_content_parts.extend(base_prompt.context)
            system_content_parts.append("</context>")

        if base_prompt.instructions:
            system_content_parts.append("\n<instructions>")
            system_content_parts.extend(base_prompt.instructions)
            system_content_parts.append("</instructions>")

        # Output Configuration
        if base_prompt.output_instructions:
            system_content_parts.append("\n<output_instructions>")
            system_content_parts.extend(base_prompt.output_instructions)
            system_content_parts.append("</output_instructions>")

        if base_prompt.outputs:
            system_content_parts.append("\n<output_schema_definition>")
            system_content_parts.append("Please provide your response using the following XML tags:")
            for output_def in base_prompt.outputs:
                 tag = output_def.get("name")
                 desc = output_def.get("description", "")
                 required = output_def.get("required", True)
                 if tag:
                     system_content_parts.append(f"- <{tag}>: {desc} {'(Required)' if required else '(Optional)'}")
            system_content_parts.append("</output_schema_definition>")

        if base_prompt.output_examples:
            system_content_parts.append("\n<output_examples>")
            for example in base_prompt.output_examples:
                 system_content_parts.append("<example>")
                 if isinstance(example, (dict, list)):
                     import json
                     system_content_parts.append(json.dumps(example, ensure_ascii=False))
                 else:
                     system_content_parts.append(str(example))
                 system_content_parts.append("</example>")
            system_content_parts.append("</output_examples>")

        system_prompt = "\n".join(system_content_parts)

        # 2. Construct User Content (Inputs)
        user_content_parts = []
        input_xml_parts = ["<inputs>"]

        # --- Prompt Templating Logic ---

        # Check defined inputs
        input_vars = {i.get('identifier'): i for i in base_prompt.inputs} if base_prompt.inputs else {}

        # A. Transcription/Target Text Injection
        # We will wrap the target text in an <input> tag with comments identifying source

        target_text_content = ""
        transcription_injected = False

        # Handle custom placeholders if they exist in system prompt (Legacy support + Hybrid)
        if 'transcription' in input_vars or 'input_text' in input_vars or 'reviewed_technical_analysis' in input_vars:
             if 'reviewed_technical_analysis' in input_vars:
                 var_name = 'reviewed_technical_analysis'
             elif 'transcription' in input_vars:
                 var_name = 'transcription'
             else:
                 var_name = 'input_text'

             placeholder = f"{{{{{var_name}}}}}"
             if placeholder in system_prompt:
                 system_prompt = system_prompt.replace(placeholder, inputs.target_text)
                 transcription_injected = True

        if not transcription_injected:
            # Standard XML Input Injection
            input_xml_parts.append("<input>")
            input_xml_parts.append(f"# {inputs.target_source or 'Target Text'}")
            input_xml_parts.append(inputs.target_text)
            input_xml_parts.append("</input>")

        # B. Rubric Injection
        if 'rubric' in input_vars:
            placeholder = "{{rubric}}"
            if placeholder in system_prompt and inputs.rubric_text:
                system_prompt = system_prompt.replace(placeholder, inputs.rubric_text)
            elif inputs.rubric_text:
                 input_xml_parts.append("<input>")
                 input_xml_parts.append(f"# RUBRIC / CRITERIA ({inputs.rubric_filename})")
                 input_xml_parts.append(inputs.rubric_text)
                 input_xml_parts.append("</input>")
        elif inputs.rubric_text:
            # If not explicitly defined in inputs but present in data, add it
             input_xml_parts.append("<input>")
             input_xml_parts.append(f"# RUBRIC / CRITERIA ({inputs.rubric_filename or 'Rubric'})")
             input_xml_parts.append(inputs.rubric_text)
             input_xml_parts.append("</input>")

        # C. Guidelines Injection
        if 'evaluation_guidelines' in input_vars:
            placeholder = "{{evaluation_guidelines}}"
            if placeholder in system_prompt and inputs.guidelines_text:
                system_prompt = system_prompt.replace(placeholder, inputs.guidelines_text)
            elif inputs.guidelines_text:
                input_xml_parts.append("<input>")
                input_xml_parts.append(f"# ADDITIONAL GUIDELINES ({inputs.guidelines_filename or 'Docs'})")
                input_xml_parts.append(inputs.guidelines_text)
                input_xml_parts.append("</input>")
        elif inputs.guidelines_text:
             input_xml_parts.append("<input>")
             input_xml_parts.append(f"# ADDITIONAL GUIDELINES ({inputs.guidelines_filename or 'Docs'})")
             input_xml_parts.append(inputs.guidelines_text)
             input_xml_parts.append("</input>")

        input_xml_parts.append("</inputs>")

        # Only add inputs block if there's content inside (more than start/end tags)
        if len(input_xml_parts) > 2:
            user_content_parts.extend(input_xml_parts)

        user_content = "\n".join(user_content_parts)

        # --- Cleanup defensivo ---
        # Si quedaron placeholders sin reemplazar (ej. el prompt declaró
        # {{rubric}} pero el caller no pasó rubric_text), los neutralizamos
        # para que el LLM NO vea la sintaxis cruda. Se reemplazan por una
        # marca explícita para que sea visible en debugging.
        leftover = re.findall(r"\{\{([a-zA-Z_][a-zA-Z0-9_]*)\}\}", system_prompt)
        if leftover:
            for var in set(leftover):
                system_prompt = system_prompt.replace(
                    f"{{{{{var}}}}}",
                    f"[INPUT '{var}' NO PROVISTO]",
                )

        return system_prompt, user_content

    # ------------------------------------------------------------------
    # Soporte multimodal (Escenarios A y C)
    # ------------------------------------------------------------------
    # Fallback no vacío para evitar que Gemini rechace el HumanMessage
    # cuando el prompt inyectó todo via {{placeholders}} en system y no hay
    # imágenes adjuntas (caso típico Escenario B con prompts _texto/_nuevo).
    # Sin esto: 'contents are required' en Gemini → exit 1 en run_experiment_B.py.
    _EMPTY_USER_FALLBACK = "Procede con la evaluación según las instrucciones del sistema."

    def _build_human_payload(
        self,
        user_content: str,
        images: Optional[List[Union[str, Path]]],
    ):
        """
        Si no hay imágenes, devuelve el string de user_content como antes
        (con fallback no vacío si quedó vacío para evitar rechazo de Gemini).
        Si hay, devuelve una lista LangChain multimodal:
            [{"type": "text", "text": user_content}, {"type": "image_url", ...}, ...]
        """
        if not images:
            # Gemini rechaza HumanMessage con contenido vacío. Si el prompt
            # ya inyectó todos los inputs en SystemMessage via placeholders,
            # user_content puede quedar "" — usar fallback explícito.
            return user_content if (user_content and user_content.strip()) else self._EMPTY_USER_FALLBACK
        # Si hay imágenes, el bloque de texto puede ir vacío SIN fallback —
        # las imágenes ya hacen al HumanMessage no-vacío para la API.
        text_block = user_content if (user_content and user_content.strip()) else ""
        blocks = [{"type": "text", "text": text_block}]
        for img_path in images:
            try:
                blocks.append(self._image_block(Path(img_path)))
            except FileNotFoundError as e:
                print(f"[analysis] WARN: imagen no encontrada {img_path}: {e}")
            except Exception as e:
                print(f"[analysis] WARN: error procesando imagen {img_path}: {e}")
        return blocks

    @staticmethod
    def _image_block(path: Path) -> dict:
        """Convierte una ruta de imagen en un bloque LangChain image_url base64."""
        if not path.exists():
            raise FileNotFoundError(str(path))
        mime, _ = mimetypes.guess_type(path.name)
        if not mime or not mime.startswith("image/"):
            mime = "image/png"
        with open(path, "rb") as fh:
            b64 = base64.b64encode(fh.read()).decode("utf-8")
        return {
            "type": "image_url",
            "image_url": {"url": f"data:{mime};base64,{b64}"},
        }
