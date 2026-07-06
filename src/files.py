"""
Origen: utils/files.py
Cambios:
  - el original aceptaba un Django UploadedFile (con .name y .read()).
  - aquí se acepta tanto un Path/str (lectura desde disco) como un objeto
    file-like (stream binario o de texto) para mantener compatibilidad sin
    arrastrar Django.
"""
import io
import logging
from pathlib import Path
from typing import IO, Union

logger = logging.getLogger(__name__)


FileLike = Union[str, Path, IO[bytes], IO[str]]


def _resolve_name_and_stream(file_obj: FileLike):
    """
    Devuelve (filename, file_handle_binario, opened_locally_flag).
    Acepta:
      - str / pathlib.Path -> abre en modo 'rb'
      - cualquier objeto con .name y .read() (stream tipo BytesIO/UploadedFile)
    """
    if isinstance(file_obj, (str, Path)):
        path = Path(file_obj)
        return path.name, path.open("rb"), True

    name = getattr(file_obj, "name", "uploaded")
    return name, file_obj, False


def extract_text_from_file(uploaded_file: FileLike) -> str:
    """
    Extract text content from a file (path or file-like object).
    Supports: .txt, .md, .json, .csv, .pdf

    Notes:
      - PDFs son leídos con pypdf.
      - Para texto, intenta utf-8 y cae a latin-1 si falla.
    """
    filename, handle, opened_locally = _resolve_name_and_stream(uploaded_file)
    filename_lower = filename.lower()
    content = ""

    try:
        # 1. Parsing PDF
        if filename_lower.endswith('.pdf'):
            try:
                import pypdf
                pdf_reader = pypdf.PdfReader(handle)
                for page in pdf_reader.pages:
                    content += (page.extract_text() or "") + "\n"
            except ImportError:
                logger.warning("pypdf not installed, cannot parse PDF.")
                return "[Error: PDF parsing requires pypdf library]"
            except Exception as e:
                logger.error(f"Error parsing PDF {filename}: {e}")
                return f"[Error parsing PDF: {e}]"

        # 2. Parsing Text-based files
        else:
            try:
                raw = handle.read()
                if isinstance(raw, bytes):
                    try:
                        content = raw.decode("utf-8")
                    except UnicodeDecodeError:
                        content = raw.decode("latin-1")
                else:
                    content = str(raw)
            except Exception as e:
                logger.error(f"Error reading file {filename}: {e}")
                return f"[Error reading file: {e}]"
    finally:
        if opened_locally:
            try:
                handle.close()
            except Exception:
                pass

    return content
