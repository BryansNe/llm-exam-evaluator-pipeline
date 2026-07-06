"""
Origen: utils/strategies/transcription/langchain.py
Cambios: imports relativos.
Lógica intacta. El bloque grande comentado del parser layer se conserva
porque es decisión consciente del autor (DIRECT PASSTHROUGH para
investigar respuestas raw del LLM).
"""
import time
import base64
import mimetypes
from typing import List, Dict, Any
from pathlib import Path

from langchain_core.messages import HumanMessage, AIMessage
from langchain_core.language_models.chat_models import BaseChatModel

from .base import TranscriptionStrategy
from .schemas import (
    PromptContext,
    TranscriptionResult,
    UsageData
)
from ...usage_normalizer import normalize_usage
from ...pricing import compute_cost, PRICING_VERIFIED_AT
from .response_parser import ResponseParserFactory


class LangChainTranscriptionStrategy(TranscriptionStrategy):
    """
    Real LangChain strategy that invokes LLMs.
    Handles text documents and images.
    """

    def generate_transcript(
        self,
        files: List[Path],
        llm: BaseChatModel,
        prompt_context: PromptContext,
        temperature: float = 1.0,
        max_tokens: int = 10000
    ) -> TranscriptionResult:
        """
        Generate transcription using LangChain.
        """
        start_time = time.time()

        try:
            # 1. Process files (separate text vs images)
            text_files_content = {}
            image_blocks = []

            for fpath in files:
                mime_type, _ = mimetypes.guess_type(fpath)
                if not mime_type:
                    mime_type = 'application/octet-stream'

                if mime_type.startswith('text/') or fpath.suffix.lower() in ['.md', '.txt', '.json', '.csv']:
                    # Treat as text document
                    try:
                        content = fpath.read_text(encoding='utf-8')
                        text_files_content[fpath.name] = content
                    except Exception as e:
                        print(f"Error reading text file {fpath}: {e}")

                elif mime_type.startswith('image/'):
                    # Treat as image input for VLM
                    try:
                        b64_data = self._encode_image(fpath)
                        image_blocks.append({
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:{mime_type};base64,{b64_data}"
                            }
                        })
                    except Exception as e:
                        print(f"Error processing image {fpath}: {e}")

                else:
                    # Fallback or unrecognized - skip or warn
                    print(f"Skipping unsupported file type: {fpath.name} ({mime_type})")

            # 2. Construct Prompt
            xml_prompt = prompt_context.to_prompt_text(file_contents=text_files_content)

            # 3. Construct Messages
            # We put the XML structure in a text block, followed by images
            message_content = [{"type": "text", "text": xml_prompt}]
            message_content.extend(image_blocks)

            messages = [
                HumanMessage(content=message_content)  # pyright: ignore[reportCallIssue, reportArgumentType]
            ]

            # 4. Invoke LLM with Retry Logic
            max_retries = 2
            attempts = 0
            final_transcript = ""
            extracted_data = {}
            usage_data_list = []
            validation_success = False
            missing_tags_final = []

            while attempts <= max_retries:
                attempts += 1
                response = llm.invoke(messages)

                # Extract normalized usage
                usage_data_list.append(normalize_usage(response))

                # Parse response content
                content_str = ""
                if isinstance(response.content, list):
                    # Handle Anthropic/List content format
                    for block in response.content:
                        if isinstance(block, dict) and block.get("type") == "text":
                            content_str += block.get("text", "")
                        elif isinstance(block, str):
                            content_str += block
                else:
                    content_str = str(response.content)

                print(f"\n--- [DEBUG] LLM Response (Attempt {attempts}) ---")
                print(content_str)
                print("-------------------------------------------------\n")

                final_transcript = content_str  # Default fallback
                current_extracted = {}
                missing_tags = []

                # --- COMMENTED OUT PARSER LAYER ---
                # THis parser takes the available tags and tries to extract them from the response
                # then it pass them cleanly to the frontend, while this is more clean
                # we actually want to pass the raw llm response cause we are researching the prompts
                # and the models responses under different configurations (prompts, temps, etc)

                # if prompt_context.outputs:
                #     # Use ResponseParser for format-aware parsing
                #     parser = ResponseParserFactory.get(prompt_context.output_format)
                #     current_extracted, missing_tags = parser.parse_response(
                #         content_str, prompt_context.outputs
                #     )
                #
                #     if not missing_tags:
                #         extracted_data = current_extracted
                #         validation_success = True
                #
                #         # Extract main content (e.g. 'transcription') for backward compat
                #         main_key = parser.get_main_content_key()
                #         if main_key and main_key in current_extracted:
                #             final_transcript = current_extracted[main_key]
                #
                #         print(f"[DEBUG] Validation passed. Extracted keys: {list(current_extracted.keys())}")
                #         break  # Success!
                #     else:
                #         missing_tags_final = missing_tags
                #         # Validation failed
                #         if attempts <= max_retries:
                #             print(f"Attempt {attempts} failed. Missing: {missing_tags}. Retrying...")
                #             messages.append(AIMessage(content=content_str))  # pyright: ignore[reportArgumentType]
                #             messages.append(HumanMessage(content=parser.build_retry_message(missing_tags)))
                #             continue
                # else:
                #     # No schema, just accept text
                #     validation_success = True
                #     break

                # DIRECT PASSTHROUGH (Raw Response)
                validation_success = True
                final_transcript = content_str
                break

            # 5. Process Final Result (Aggregate Usage)
            latency_ms = int((time.time() - start_time) * 1000)

            total_input = sum(u['input_tokens'] for u in usage_data_list)
            total_output = sum(u['output_tokens'] for u in usage_data_list)
            total_reasoning = sum(u.get('reasoning_tokens', 0) for u in usage_data_list)
            total_cache_read = sum(u.get('cache_read_tokens', 0) for u in usage_data_list)
            total_cache_write = sum(u.get('cache_creation_tokens', 0) for u in usage_data_list)
            model_name = usage_data_list[-1]['model'] if usage_data_list else "unknown"

            # Metadata crudo de uso por llamada (auditoría / recálculo de costo).
            raw_usage_per_call = [
                u.get('raw_usage_metadata') or {} for u in usage_data_list
            ]

            # Calcular costo USD usando src.pricing (con cache + reasoning).
            cost_breakdown = compute_cost(
                model_name,
                input_tokens=total_input,
                output_tokens=total_output,
                reasoning_tokens=total_reasoning,
                cache_read_tokens=total_cache_read,
                cache_creation_tokens=total_cache_write,
            )

            usage = UsageData(
                input_tokens=total_input,
                output_tokens=total_output,
                total_tokens=total_input + total_output,
                reasoning_tokens=total_reasoning,
                cache_read_tokens=total_cache_read,
                cache_creation_tokens=total_cache_write,
                model=model_name,
                latency_ms=latency_ms,
                cost_input_usd=cost_breakdown["cost_input_usd"],
                cost_output_usd=cost_breakdown["cost_output_usd"],
                cost_reasoning_usd=cost_breakdown["cost_reasoning_usd"],
                cost_cache_read_usd=cost_breakdown["cost_cache_read_usd"],
                cost_cache_write_usd=cost_breakdown["cost_cache_write_usd"],
                cost_total_usd=cost_breakdown["cost_total_usd"],
                cost_usd=cost_breakdown["cost_total_usd"] or 0.0,  # legacy alias
                pricing_known=cost_breakdown["pricing_known"],
                pricing_verified_at=cost_breakdown["verified_at"],
                raw_usage={"per_call": raw_usage_per_call},
                extra={
                    "retries": attempts - 1,
                    "extracted_outputs": extracted_data,
                }
            )

            error_msg = None
            if not validation_success and prompt_context.outputs:
                 error_msg = f"Error: La respuesta está incompleta. Faltan los tags requeridos: {', '.join(f'<{t}>' for t in missing_tags_final)}. Es posible que el 'Max Tokens' sea muy bajo."

            return TranscriptionResult(
                transcription=final_transcript,  # pyright: ignore[reportArgumentType]
                extracted_outputs=extracted_data,
                usage=usage,
                success=validation_success,
                error_message=error_msg
            )

        except Exception as e:
            return TranscriptionResult.from_error(str(e))

    def _encode_image(self, image_path: Path) -> str:
        """Encode image file to base64 string."""
        with open(image_path, "rb") as image_file:
            return base64.b64encode(image_file.read()).decode('utf-8')
