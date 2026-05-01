"""Utility functions for the CAD-CAM system."""

import json
import re
import logging
from typing import Any

logger = logging.getLogger(__name__)

def clean_json_text(text: str) -> str:
    """Strip markdown ticks and other debris from LLM JSON output.
    
    Gemini often wraps JSON in ```json ... ``` or just ``` ... ```.
    This function extracts only the JSON part.
    """
    if not text:
        return ""
    
    # Remove markdown code blocks if present
    # Matches ```json { ... } ``` or ``` { ... } ```
    json_match = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', text, re.DOTALL)
    if json_match:
        return json_match.group(1).strip()
    
    # If no code blocks, try to find the first '{' and last '}'
    first_brace = text.find('{')
    last_brace = text.rfind('}')
    
    if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
        return text[first_brace:last_brace + 1].strip()
    
    return text.strip()

def safe_json_loads(text: str) -> Any:
    """Safely load JSON from a potentially messy string."""
    cleaned = clean_json_text(text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as e:
        logger.error(f"Failed to parse JSON: {e}\nOriginal text: {text[:200]}...")
        raise
