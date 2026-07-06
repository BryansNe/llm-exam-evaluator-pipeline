"""
Origen: transcriptions/record_utils.py
Cambios:
  - se elimina la dependencia de django.db.models.Q (no hay ORM en esta versión).
  - build_record_type_filter ahora devuelve una lambda/función que filtra
    una lista de Transcription en memoria, manteniendo la misma semántica.
"""
from typing import Callable, Iterable, List

from .models import Transcription, RecordType


def resolve_record_type(record: Transcription) -> str:
    """Devuelve el record_type validado del registro."""
    return Transcription.normalize_record_type(getattr(record, "record_type", None) and
                                                (record.record_type.value
                                                 if hasattr(record.record_type, "value")
                                                 else record.record_type))


def build_record_type_filter(record_type: str) -> Callable[[Iterable[Transcription]], List[Transcription]]:
    """
    Equivalente in-memory del Q(record_type=normalized_type) original.
    Devuelve una función que filtra un iterable de Transcription.
    """
    normalized_type = Transcription.normalize_record_type(record_type)

    def _filter(records: Iterable[Transcription]) -> List[Transcription]:
        return [r for r in records if resolve_record_type(r) == normalized_type]

    return _filter
