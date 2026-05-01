"""Base agent class wrapping the Google Gemini API via google-genai.

Provides structured output parsing, retry logic, and model routing
for all specialized agents (Planner, Generator, Evaluator, Synthesizer).
"""

from __future__ import annotations
import logging
import json
import os
import re
import asyncio
import time
from typing import Any, Optional, TypeVar, Type, Dict, List

from pydantic import BaseModel
from google import genai
from google.genai import types
from src.utils.json_utils import clean_json_text

from src.config import get_settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class BaseAgent:
    """Base class for all LLM agents in the CAD-CAM pipeline.
    
    Wraps the Google Gemini API with:
    - Configurable system prompt and model selection
    - Structured output via Pydantic model + response_schema
    - Retry logic with exponential backoff (respects free tier rate limits)
    - Token usage tracking
    """

    def __init__(
        self,
        name: str,
        system_prompt: str,
        use_pro_model: bool = True,
        temperature: Optional[float] = None,
    ):
        """Initialize the agent.
        
        Args:
            name: Human-readable agent name for logging
            system_prompt: System instruction defining agent behavior  
            use_pro_model: If True, use Gemini Pro; if False, use Gemini Flash
            temperature: Override default temperature (from settings if None)
        """
        self.name = name
        self.system_prompt = system_prompt
        self.use_pro_model = use_pro_model
        
        settings = get_settings()
        self.model_name = settings.pro_model if use_pro_model else settings.flash_model
        self.temperature = temperature if temperature is not None else settings.temperature
        self.api_key = settings.gemini_api_key
        self.auth_mode = settings.auth_mode
        self.client, self.auth_source = self._create_client(settings)
            
        # Token tracking
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.call_count = 0

    def _create_client(self, settings) -> tuple[genai.Client, str]:
        """Create a GenAI client using the configured auth contract."""
        mode = (settings.auth_mode or "adc").lower()
        if mode not in {"adc", "api_key", "auto"}:
            raise RuntimeError(
                f"Invalid AUTH_MODE='{settings.auth_mode}'. Use one of: adc, api_key, auto"
            )

        if mode == "api_key":
            if not self.api_key:
                raise RuntimeError("AUTH_MODE=api_key requires GEMINI_API_KEY to be set")
            logger.info(f"[{self.name}] Using API key authentication")
            return genai.Client(api_key=self.api_key), "api_key"

        adc_path = settings.resolve_adc_credentials_path()
        if adc_path:
            # Keep explicit path so downstream auth libraries resolve deterministically.
            os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(adc_path)

        should_try_adc = mode == "adc" or (mode == "auto" and adc_path is not None)
        adc_error: Optional[Exception] = None

        if should_try_adc:
            try:
                client = genai.Client(
                    vertexai=True,
                    project=settings.google_cloud_project,
                    location=settings.google_cloud_location,
                )
                logger.info(
                    f"[{self.name}] Using Vertex AI ADC authentication "
                    f"(project={settings.google_cloud_project}, location={settings.google_cloud_location})"
                )
                return client, "adc"
            except Exception as exc:
                adc_error = exc
                logger.warning(f"[{self.name}] ADC initialization failed: {exc}")

                if mode == "adc" and not (settings.adc_fallback_to_api_key and self.api_key):
                    raise RuntimeError(
                        "ADC authentication is enabled but could not initialize. "
                        "Run `gcloud auth application-default login` and verify "
                        "GOOGLE_CLOUD_PROJECT / GOOGLE_CLOUD_LOCATION."
                    ) from exc

        if self.api_key:
            logger.info(f"[{self.name}] Falling back to API key authentication")
            return genai.Client(api_key=self.api_key), "api_key"

        if mode == "auto":
            raise RuntimeError(
                "No valid authentication found. Configure ADC with "
                "`gcloud auth application-default login` or set GEMINI_API_KEY."
            ) from adc_error

        raise RuntimeError(
            "ADC authentication selected but no usable ADC credentials were found. "
            "Run `gcloud auth application-default login` on this machine."
        ) from adc_error

    @staticmethod
    def _is_auth_error(error: Exception) -> bool:
        """Detect auth/permission failures that should not be retried."""
        msg = str(error).lower()
        signals = (
            "unauth",
            "permission",
            "credential",
            "application default credentials",
            "access token",
            "invalid grant",
            "401",
            "403",
        )
        return any(token in msg for token in signals)

    def generate(
        self,
        prompt: Any,
        response_model: Type[T],
        max_retries: int = 5,
    ) -> T:
        """Generate a structured response from the LLM.
        
        Args:
            prompt: User prompt to send to the model
            response_model: Pydantic model class for structured output
            max_retries: Number of retries on failure
            
        Returns:
            Parsed Pydantic model instance
            
        Raises:
            RuntimeError: If all retries are exhausted
        """
        last_error = None
        
        for attempt in range(max_retries):
            try:
                logger.info(
                    f"[{self.name}] Attempt {attempt + 1}/{max_retries} "
                    f"using {self.model_name}"
                )

                response = self.client.models.generate_content(
                    model=self.model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=self.system_prompt,
                        temperature=self.temperature,
                        response_mime_type="application/json",
                        response_schema=response_model,
                    ),
                )

                # Track token usage
                if response.usage_metadata:
                    self.total_input_tokens += response.usage_metadata.prompt_token_count or 0
                    self.total_output_tokens += response.usage_metadata.candidates_token_count or 0
                self.call_count += 1

                # Parse the structured output
                raw_text = response.text
                if not raw_text:
                    raise ValueError("Empty response from model")

                from src.utils.json_utils import clean_json_text
                cleaned_text = clean_json_text(raw_text)
                parsed = response_model.model_validate_json(cleaned_text)
                logger.info(f"[{self.name}] Successfully parsed response")
                return parsed

            except Exception as e:
                last_error = e
                logger.warning(
                    f"[{self.name}] Attempt {attempt + 1} failed: {e}"
                )

                if self._is_auth_error(e):
                    logger.error(f"[{self.name}] Authentication error detected; aborting retries")
                    break
                
                if attempt < max_retries - 1:
                    # Longer backoff for free tier rate limits: 10s, 20s, 30s, 45s, 60s
                    error_str = str(e).lower()
                    if '429' in error_str or 'quota' in error_str or 'rate' in error_str:
                        wait_time = min(10 * (attempt + 1), 60)
                        logger.info(f"[{self.name}] Rate limited. Waiting {wait_time}s...")
                    else:
                        wait_time = 2 ** (attempt + 1)
                        logger.info(f"[{self.name}] Retrying in {wait_time}s...")
                    time.sleep(wait_time)

        raise RuntimeError(
            f"[{self.name}] All {max_retries} attempts failed. "
            f"Last error: {last_error}"
        )

    def generate_text(
        self,
        prompt: Any,
        max_retries: int = 5,
    ) -> str:
        """Generate an unstructured text response.
        
        Used when free-form text is needed instead of structured JSON.
        
        Args:
            prompt: User prompt
            max_retries: Number of retries on failure
            
        Returns:
            Raw text response string
        """
        last_error = None
        
        for attempt in range(max_retries):
            try:
                response = self.client.models.generate_content(
                    model=self.model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=self.system_prompt,
                        temperature=self.temperature,
                    ),
                )
                
                if response.usage_metadata:
                    self.total_input_tokens += response.usage_metadata.prompt_token_count or 0
                    self.total_output_tokens += response.usage_metadata.candidates_token_count or 0
                self.call_count += 1
                
                return response.text or ""
                
            except Exception as e:
                last_error = e
                if self._is_auth_error(e):
                    break
                if attempt < max_retries - 1:
                    time.sleep(2 ** (attempt + 1))
        
        raise RuntimeError(
            f"[{self.name}] Text generation failed after {max_retries} attempts: {last_error}"
        )

    def get_usage_summary(self) -> dict[str, Any]:
        """Get a summary of token usage for this agent."""
        return {
            "agent": self.name,
            "model": self.model_name,
            "calls": self.call_count,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
        }
