"""
Origen: utils/strategies/analysis/schemas.py
Cambios: ninguno (sin dependencias Django).
"""
from pydantic import BaseModel
from typing import Optional, Dict, Any, List
from pathlib import Path

class AnalysisInputs(BaseModel):
    """
    Inputs required for technical analysis.
    """
    target_text: str
    rubric_text: Optional[str] = None
    guidelines_text: Optional[str] = None

    # Metadata for tracking
    rubric_filename: Optional[str] = None
    guidelines_filename: Optional[str] = None
    target_source: str

class AnalysisResult(BaseModel):
    """
    Result of the analysis generation.
    """
    analysis_text: str
    usage: Dict[str, Any]  # Token usage stats
    success: bool = True
    error_message: Optional[str] = None
