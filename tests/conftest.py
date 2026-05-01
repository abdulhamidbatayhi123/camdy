"""Global pytest fixtures for safe, offline test execution."""

from __future__ import annotations

from typing import Any, Type

import pytest
from pydantic import BaseModel

from src.services.llm_service import VertexLLMClient


def _mock_schema_instance(target_schema: Type[BaseModel]) -> BaseModel:
    """Return a deterministic schema instance for mocked Vertex responses."""
    name = target_schema.__name__

    if name == "DummyOutput":
        return target_schema.model_validate({"result": "ok"})

    if name == "GeometryParametersOutput":
        return target_schema.model_validate(
            {
                "bounding_box_mm": {
                    "length_mm": 10.0,
                    "width_mm": 10.0,
                    "height_mm": 10.0,
                },
                "features": [],
                "critical_dimensions": {},
                "material_notes": "",
                "confidence": 0.9,
            }
        )

    if name == "JudgeCritiqueOutput":
        return target_schema.model_validate(
            {
                "overall_pass": True,
                "confidence": 0.9,
                "violations": [],
                "recommendations": [],
                "summary": "Mocked evaluator output",
            }
        )

    if name == "ToolpathStrategyOutput":
        return target_schema.model_validate(
            {
                "operations": [
                    {
                        "operation_type": "facing",
                        "tool_id": "T1",
                        "target_depth_mm": -0.5,
                        "feed_rate_mm_min": 300.0,
                        "spindle_rpm": 3000,
                    }
                ],
                "estimated_machining_time_min": 2.5,
                "safety_check_passed": True,
            }
        )

    # Fallback: construct without validation for schemas not exercised by tests.
    return target_schema.model_construct()


@pytest.fixture(autouse=True)
def mock_vertex_llm_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent live Vertex calls during tests by patching the service client."""

    def _fake_init(self: VertexLLMClient) -> None:
        return None

    def _fake_generate(
        self: VertexLLMClient,
        prompt: str,
        target_schema: Type[BaseModel],
        model_tier: Any,
        image_base64: str | None = None,
        system_instruction: str | None = None,
        temperature: float | None = None,
    ) -> BaseModel:
        return _mock_schema_instance(target_schema)

    monkeypatch.setattr(VertexLLMClient, "__init__", _fake_init)
    monkeypatch.setattr(VertexLLMClient, "generate_structured_output", _fake_generate)
