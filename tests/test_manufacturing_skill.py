"""Wave 6 tests for ManufacturingSkill schema and tool constraints."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.agents.flow_skills import ManufacturingInput, ManufacturingSkill
from src.models.flow_skill import (
    GeometryParametersOutput,
    MachineConstraints,
    ToolpathStrategyOutput,
)
from src.services.llm_service import ModelTier


def _sample_geometry() -> GeometryParametersOutput:
    return GeometryParametersOutput.model_validate(
        {
            "bounding_box_mm": {
                "length_mm": 100.0,
                "width_mm": 50.0,
                "height_mm": 20.0,
            },
            "features": [
                {
                    "feature_type": "pocket",
                    "parameters": {"length_mm": 40.0, "width_mm": 20.0, "depth_mm": 5.0},
                    "position_mm": [0.0, 0.0, 0.0],
                }
            ],
            "critical_dimensions": {"pocket_depth_mm": 5.0},
            "material_notes": "aluminum",
            "confidence": 0.95,
        }
    )


def _sample_machine() -> MachineConstraints:
    return MachineConstraints.model_validate(
        {
            "max_rpm": 12000,
            "table_x_mm": 300.0,
            "table_y_mm": 200.0,
            "z_clearance_mm": 120.0,
            "tool_library": ["T1", "T2", "T5"],
        }
    )


def test_toolpath_strategy_schema_safety_rejects_invalid_values() -> None:
    """Schema must reject invalid operation_type and non-negative cutting depth."""
    with pytest.raises(ValidationError):
        ToolpathStrategyOutput.model_validate(
            {
                "operations": [
                    {
                        "operation_type": "drilling",  # invalid Literal
                        "tool_id": "T1",
                        "target_depth_mm": 1.0,  # must be < 0
                        "feed_rate_mm_min": 250.0,
                        "spindle_rpm": 8000,
                    }
                ],
                "estimated_machining_time_min": 3.0,
                "safety_check_passed": True,
            }
        )


def test_manufacturing_skill_enforces_tool_library_prompt_and_pro_tier(monkeypatch: pytest.MonkeyPatch) -> None:
    """ManufacturingSkill must route to PRO and include strict tool-library rules in prompt."""
    captured: dict[str, object] = {}

    def _fake_generate(prompt, target_schema, model_tier, image_base64=None, system_instruction=None, temperature=None):
        captured["prompt"] = prompt
        captured["model_tier"] = model_tier

        # Enforce tool-library behavior at prompt-contract level.
        assert "Use ONLY tool IDs that appear in machine.tool_library" in prompt
        assert "Available Tools:" in prompt
        assert "T1" in prompt and "T2" in prompt and "T5" in prompt

        return target_schema.model_validate(
            {
                "operations": [
                    {
                        "operation_type": "facing",
                        "tool_id": "T1",
                        "target_depth_mm": -0.4,
                        "feed_rate_mm_min": 280.0,
                        "spindle_rpm": 5000,
                    }
                ],
                "estimated_machining_time_min": 1.8,
                "safety_check_passed": True,
            }
        )

    skill = ManufacturingSkill()
    monkeypatch.setattr(skill.client, "generate_structured_output", _fake_generate)

    output = skill.execute(
        ManufacturingInput(
            geometry=_sample_geometry(),
            machine=_sample_machine(),
        )
    )

    assert output.safety_check_passed is True
    assert output.operations[0].tool_id == "T1"
    assert captured["model_tier"] == ModelTier.PRO
