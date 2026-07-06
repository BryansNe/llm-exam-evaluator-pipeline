"""
Origen: utils/strategies/transcription/response_parser.py
Cambios: ninguno (sin dependencias Django).

Nota: la rama "build_schema_instructions" SIGUE siendo usada por
PromptContext.to_prompt_text(). La rama "parse_response" está deshabilitada
en LangChainTranscriptionStrategy/LangChainAnalysisStrategy por decisión
explícita del autor (DIRECT PASSTHROUGH para investigación de prompts).
"""
import re
import json
from abc import ABC, abstractmethod
from typing import Dict, List, Any, Optional, Tuple


class ResponseParser(ABC):
    """
    Abstract base for response parsers.
    Each format (XML, JSON) implements its own parsing & prompt injection logic.
    """

    @abstractmethod
    def build_schema_instructions(self, outputs: List[Dict[str, Any]]) -> str:
        """Build the schema instruction text to inject into the prompt."""
        ...

    @abstractmethod
    def parse_response(
        self, content: str, outputs: List[Dict[str, Any]]
    ) -> Tuple[Dict[str, Any], List[str]]:
        """
        Parse the LLM response and extract fields.
        Returns (extracted_data, missing_required_fields).
        """
        ...

    @abstractmethod
    def build_retry_message(self, missing_fields: List[str]) -> str:
        """Build an error/retry message when required fields are missing."""
        ...

    @abstractmethod
    def get_main_content_key(self) -> Optional[str]:
        """Return the key that holds the main 'transcription' content, if any."""
        ...


class XmlResponseParser(ResponseParser):
    """Parses LLM responses that use XML tags."""

    def build_schema_instructions(self, outputs: List[Dict[str, Any]]) -> str:
        lines = [
            "<output_format_instructions>",
            "Your response MUST be wrapped in the following XML tags based on the schema:",
        ]
        for field in outputs:
            name = field.get("name", "")
            desc = field.get("description", "")
            req = "(Required)" if field.get("required", True) else "(Optional)"
            lines.append(f"<{name}>\n{desc} {req}\n</{name}>")
        lines.append("</output_format_instructions>")
        return "\n".join(lines)

    def parse_response(
        self, content: str, outputs: List[Dict[str, Any]]
    ) -> Tuple[Dict[str, Any], List[str]]:
        extracted = {}
        missing = []

        for field in outputs:
            tag = field.get("name", "")
            required = field.get("required", True)

            pattern = re.compile(f"<{tag}>(.*?)</{tag}>", re.DOTALL)
            match = pattern.search(content)

            if match:
                extracted[tag] = match.group(1).strip()
            elif required:
                missing.append(tag)

        return extracted, missing

    def build_retry_message(self, missing_fields: List[str]) -> str:
        tags = ", ".join(f"<{t}>" for t in missing_fields)
        return (
            f"Error: Your response is missing the following required XML tags: {tags}. "
            "Please try again and ensure ALL required tags are present."
        )

    def get_main_content_key(self) -> Optional[str]:
        return "transcription"


class JsonResponseParser(ResponseParser):
    """Parses LLM responses that use JSON format."""

    def build_schema_instructions(self, outputs: List[Dict[str, Any]]) -> str:
        lines = [
            "<output_format_instructions>",
            "Your response MUST be a valid JSON object with the following fields:",
        ]
        for field in outputs:
            name = field.get("name", "")
            desc = field.get("description", "")
            ftype = field.get("type", "string")
            req = "(Required)" if field.get("required", True) else "(Optional)"
            children = field.get("children", [])

            if children:
                lines.append(f'  "{name}": ({ftype}) {desc} {req}')
                lines.append(self._render_children(children, indent=4))
            else:
                lines.append(f'  "{name}": ({ftype}) {desc} {req}')

        lines.append("")
        lines.append("IMPORTANT: Return ONLY valid JSON. Do not wrap it in markdown code fences.")
        lines.append("</output_format_instructions>")
        return "\n".join(lines)

    def _render_children(self, children: List[Dict], indent: int = 4) -> str:
        """Recursively render nested field descriptions."""
        lines = []
        pad = " " * indent
        for child in children:
            name = child.get("name", "")
            desc = child.get("description", "")
            ftype = child.get("type", "string")
            req = "(Required)" if child.get("required", True) else "(Optional)"
            lines.append(f'{pad}"{name}": ({ftype}) {desc} {req}')
            sub_children = child.get("children", [])
            if sub_children:
                lines.append(self._render_children(sub_children, indent + 4))
        return "\n".join(lines)

    def parse_response(
        self, content: str, outputs: List[Dict[str, Any]]
    ) -> Tuple[Dict[str, Any], List[str]]:
        # Strip markdown code fences if present
        cleaned = content.strip()
        cleaned = re.sub(r"^```(?:json)?\s*\n?", "", cleaned)
        cleaned = re.sub(r"\n?```\s*$", "", cleaned)
        cleaned = cleaned.strip()

        try:
            parsed = json.loads(cleaned)
        except json.JSONDecodeError:
            # Try to find JSON object in the text
            match = re.search(r"\{.*\}", cleaned, re.DOTALL)
            if match:
                try:
                    parsed = json.loads(match.group(0))
                except json.JSONDecodeError:
                    # Return all required fields as missing
                    missing = [f.get("name", "") for f in outputs if f.get("required", True)]
                    return {}, missing
            else:
                missing = [f.get("name", "") for f in outputs if f.get("required", True)]
                return {}, missing

        if not isinstance(parsed, dict):
            missing = [f.get("name", "") for f in outputs if f.get("required", True)]
            return {}, missing

        # Validate required fields (including nested)
        missing = self._check_missing(parsed, outputs)
        return parsed, missing

    def _check_missing(
        self, data: Dict, outputs: List[Dict[str, Any]], prefix: str = ""
    ) -> List[str]:
        """Recursively check for missing required fields."""
        missing = []
        for field in outputs:
            name = field.get("name", "")
            required = field.get("required", True)
            full_name = f"{prefix}.{name}" if prefix else name

            if name not in data:
                if required:
                    missing.append(full_name)
            else:
                # Check children
                children = field.get("children", [])
                if children and isinstance(data[name], dict):
                    missing.extend(self._check_missing(data[name], children, full_name))
        return missing

    def build_retry_message(self, missing_fields: List[str]) -> str:
        fields = ", ".join(f'"{f}"' for f in missing_fields)
        return (
            f"Error: Your JSON response is missing the following required fields: {fields}. "
            "Please try again and return a complete, valid JSON object with ALL required fields."
        )

    def get_main_content_key(self) -> Optional[str]:
        return "transcription"


class ResponseParserFactory:
    """Factory to get the appropriate parser."""

    _parsers = {
        "xml": XmlResponseParser,
        "json": JsonResponseParser,
    }

    @classmethod
    def get(cls, format_type: str) -> ResponseParser:
        parser_cls = cls._parsers.get(format_type, XmlResponseParser)
        return parser_cls()
