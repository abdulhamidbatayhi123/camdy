"""Vertex AI LLM service for constrained and multimodal generation.

Centralizes model access for Flow Engineering skills using ADC-based authentication.
"""

from __future__ import annotations

import base64
import logging
from enum import Enum
from typing import Any, Optional, Type, TypeVar

from pydantic import BaseModel

try:
    import vertexai
    from vertexai.generative_models import GenerationConfig, GenerativeModel, Part
except ImportError:  # pragma: no cover - exercised only when dependency missing
    vertexai = None
    GenerationConfig = None
    GenerativeModel = Any
    Part = None

from src.config import get_settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class ModelTier(str, Enum):
    """Routing tiers for model selection based on task complexity."""

    FLASH = "flash"
    PRO = "pro"


class VertexLLMClient:
    """Production Vertex AI client using ADC and constrained decoding.

    Uses Vertex AI `response_schema` for deterministic JSON output and supports
    optional multimodal payloads (text + inline PNG image).
    """

    DEFAULT_FLASH_MODEL = "gemini-1.5-flash-002"
    DEFAULT_PRO_MODEL = "gemini-1.5-pro-002"

    def __init__(self) -> None:
        if vertexai is None or GenerationConfig is None or Part is None:
            raise ImportError(
                "Vertex AI SDK is not installed. Install google-cloud-aiplatform to use VertexLLMClient."
            )

        settings = get_settings()
        self.settings = settings

        # ADC-based initialization. No API keys are used here.
        vertexai.init(
            project=settings.google_cloud_project,
            location=settings.google_cloud_location,
        )

        self._model_names: dict[ModelTier, str] = {
            ModelTier.FLASH: self.DEFAULT_FLASH_MODEL,
            ModelTier.PRO: self.DEFAULT_PRO_MODEL,
        }

        self._model_cache: dict[ModelTier, GenerativeModel] = {
            tier: GenerativeModel(model_name)
            for tier, model_name in self._model_names.items()
        }

        logger.info(
            "[VertexLLMClient] Initialized with ADC (project=%s, location=%s)",
            settings.google_cloud_project,
            settings.google_cloud_location,
        )

    def generate_structured_output(
        self,
        prompt: str,
        target_schema: Type[T],
        model_tier: ModelTier,
        image_base64: Optional[str] = None,
        system_instruction: Optional[str] = None,
        temperature: Optional[float] = None,
    ) -> T:
        """Generate schema-constrained output from Vertex AI.

        Args:
            prompt: User text prompt.
            target_schema: Pydantic model class for constrained JSON decoding.
            model_tier: ModelTier.FLASH or ModelTier.PRO.
            image_base64: Optional PNG image in base64 or data URI format.
            system_instruction: Optional per-call system instruction.
            temperature: Optional sampling override.

        Returns:
            Parsed and validated instance of target_schema.

        Raises:
            RuntimeError: If Vertex returns an empty payload.
            ValueError: If base64 image parsing fails.
            pydantic.ValidationError: If output cannot be validated.
        """

        model = self._resolve_model(model_tier, system_instruction)
        contents = self._build_contents(prompt, image_base64)

        config = GenerationConfig(
            temperature=self.settings.temperature if temperature is None else temperature,
            response_mime_type="application/json",
            response_schema=target_schema.model_json_schema(),
        )

        response = model.generate_content(contents=contents, generation_config=config)
        raw_text = (response.text or "").strip()
        if not raw_text:
            raise RuntimeError("Vertex AI returned an empty structured response")

        return target_schema.model_validate_json(raw_text)

    def _resolve_model(
        self,
        model_tier: ModelTier,
        system_instruction: Optional[str],
    ) -> GenerativeModel:
        """Resolve a model instance, applying system instruction per call if needed."""

        if system_instruction:
            return GenerativeModel(
                self._model_names[model_tier],
                system_instruction=system_instruction,
            )
        return self._model_cache[model_tier]

    @staticmethod
    def _build_contents(prompt: str, image_base64: Optional[str]) -> list[object] | str:
        """Build text-only or multimodal payload for Vertex generate_content."""

        if not image_base64:
            return prompt

        normalized = image_base64.strip()
        if normalized.startswith("data:image/"):
            try:
                normalized = normalized.split(",", 1)[1]
            except IndexError as exc:
                raise ValueError("Invalid data URI image payload") from exc

        try:
            image_bytes = base64.b64decode(normalized)
        except Exception as exc:
            raise ValueError("Invalid base64 image payload") from exc

        return [prompt, Part.from_data(data=image_bytes, mime_type="image/png")]
