"""Centralized configuration using Pydantic BaseSettings with .env support."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal
from pydantic_settings import BaseSettings
from pydantic import Field


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env file."""

    # ── Authentication ─────────────────────────────────────────────────
    auth_mode: Literal["adc", "api_key", "auto"] = Field(
        default="adc",
        description="Authentication mode: adc (Vertex AI ADC), api_key (AI Studio), or auto",
    )
    adc_fallback_to_api_key: bool = Field(
        default=True,
        description="Allow fallback to GEMINI_API_KEY if ADC initialization fails",
    )
    google_application_credentials: str = Field(
        default="",
        description="Optional explicit path to application_default_credentials.json",
    )

    # ── Gemini API ──────────────────────────────────────────────────────
    gemini_api_key: str = Field(
        default="", 
        description="Google Gemini API key. Leave empty to use Vertex AI ADC."
    )
    google_cloud_project: str = Field(
        default="project-44bc6f27-3ef5-4615-8a7",
        description="Google Cloud Project ID for Vertex AI"
    )
    google_cloud_location: str = Field(
        default="us-central1",
        description="Google Cloud Location for Vertex AI"
    )
    pro_model: str = Field(
        default="gemini-2.5-pro",
        description="Model for critical reasoning (Planner, Evaluator, Synthesizer)"
    )
    flash_model: str = Field(
        default="gemini-2.5-flash",
        description="Model for high-volume generation (Generator agents)"
    )

    # ── CAD Agent Configuration ──────────────────────────────────────────
    num_candidates: int = Field(
        default=3,
        ge=1, le=5,
        description="Number of parallel candidate designs to generate"
    )
    max_parallel_workers: int = Field(
        default=3,
        ge=1,
        le=8,
        description="Maximum workers for parallel CAD candidate generation/execution",
    )
    max_iterations: int = Field(
        default=5,
        ge=1, le=10,
        description="Maximum CAD ReAct loop iterations before stopping"
    )
    enable_council: bool = Field(
        default=False,
        description="Enable Expert Council deliberation before CAD loop",
    )
    council_require_consensus: bool = Field(
        default=False,
        description="If true, stop and request user input when council has unresolved concerns",
    )
    enable_skill_router: bool = Field(
        default=False,
        description="Enable expert skill routing and context capsules before CAD generation",
    )
    skill_router_policy_mode: Literal["hybrid", "policy_only", "llm_only"] = Field(
        default="hybrid",
        description="Role selection mode for skill router",
    )
    max_skill_agents: int = Field(
        default=3,
        ge=1,
        le=5,
        description="Maximum number of expert skill agents selected per request",
    )
    max_skill_parallel_workers: int = Field(
        default=3,
        ge=1,
        le=5,
        description="Maximum parallel workers for expert skill agent analysis",
    )
    skill_capsule_item_limit: int = Field(
        default=6,
        ge=2,
        le=12,
        description="Maximum items kept per capsule section after merge/dedup",
    )
    skill_summary_max_chars: int = Field(
        default=1800,
        ge=400,
        le=5000,
        description="Maximum characters for merged expert capsule summary",
    )
    temperature: float = Field(
        default=0.7,
        ge=0.0, le=2.0,
        description="LLM sampling temperature"
    )

    # ── CAM Configuration ────────────────────────────────────────────────
    max_cam_iterations: int = Field(
        default=3,
        ge=1, le=5,
        description="Maximum CAM ReAct loop iterations for G-code refinement"
    )
    default_material: str = Field(
        default="aluminum_6061",
        description="Default workpiece material for cutting parameter selection"
    )
    default_tool_diameter: float = Field(
        default=6.0,
        description="Default end mill diameter in mm"
    )

    # ── Execution ───────────────────────────────────────────────────────
    execution_timeout: int = Field(
        default=30,
        description="Timeout in seconds for CadQuery script execution"
    )
    rate_limit_delay: int = Field(
        default=0,
        ge=0, le=30,
        description="Delay in seconds between API calls (0 for paid tier, 5 for free tier)"
    )
    total_run_time_budget_seconds: int = Field(
        default=900,
        ge=60,
        le=7200,
        description="Hard total runtime budget for one pipeline run",
    )
    skill_router_time_budget_seconds: int = Field(
        default=60,
        ge=10,
        le=600,
        description="Time budget for expert skill routing and capsule generation",
    )
    cad_iteration_time_budget_seconds: int = Field(
        default=180,
        ge=30,
        le=1200,
        description="Soft time budget per CAD iteration",
    )

    # ── Paths ───────────────────────────────────────────────────────────
    output_dir: Path = Field(
        default=Path("output"),
        description="Directory for generated CAD/CAM output files"
    )

    model_config = {
        "env_file": ".env",
        "env_file_encoding": "utf-8",
        "case_sensitive": False,
    }

    def ensure_output_dir(self) -> Path:
        """Create the output directory if it doesn't exist and return it."""
        self.output_dir.mkdir(parents=True, exist_ok=True)
        return self.output_dir

    def resolve_adc_credentials_path(self) -> Path | None:
        """Resolve ADC credentials path from explicit env/config and gcloud defaults."""
        candidates: list[Path] = []

        if self.google_application_credentials:
            candidates.append(Path(self.google_application_credentials).expanduser())

        env_path = os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
        if env_path:
            env_candidate = Path(env_path).expanduser()
            if env_candidate not in candidates:
                candidates.append(env_candidate)

        if os.name == "nt":
            appdata = os.getenv("APPDATA", "").strip()
            if appdata:
                candidates.append(
                    Path(appdata) / "gcloud" / "application_default_credentials.json"
                )
        else:
            candidates.append(
                Path.home() / ".config" / "gcloud" / "application_default_credentials.json"
            )

        for path in candidates:
            if path.exists():
                return path

        return None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Create and return a cached Settings singleton. Only reads .env once."""
    return Settings()
