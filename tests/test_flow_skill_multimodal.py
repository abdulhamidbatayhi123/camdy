"""Unit tests for Flow Engineering multimodal evaluation support."""

from __future__ import annotations

import base64
from typing import Optional, Type
from unittest.mock import Mock

from pydantic import BaseModel

from src.agents.flow_skills import EvaluatorSkill
from src.models.flow_skill import (
    BaseSkill,
    DesignBriefStrict,
    GeometryParametersOutput,
    JudgeCritiqueOutput,
    SkillInvocationResult,
    execute_skill_with_circuit_breaker,
)
from src.services.llm_service import ModelTier


class DummyInput(BaseModel):
    value: str


class DummyOutput(BaseModel):
    result: str


class DummyMultimodalSkill(BaseSkill[DummyInput, DummyOutput]):
    def input_schema(self) -> Type[DummyInput]:
        return DummyInput

    def output_schema(self) -> Type[DummyOutput]:
        return DummyOutput

    def execute(self, input_data: DummyInput, image_base64: Optional[str] = None) -> DummyOutput:
        return self._invoke_llm(
            prompt=f"Process {input_data.value}",
            image_base64=image_base64,
        )


class TestFlowSkillMultimodal:
    def test_invoke_llm_builds_multimodal_payload(self) -> None:
        skill = DummyMultimodalSkill(name="DummyMultimodalSkill")
        captured = {}

        class FakeClient:
            def generate_structured_output(self, prompt, target_schema, model_tier, image_base64=None):
                captured["prompt"] = prompt
                captured["target_schema"] = target_schema
                captured["model_tier"] = model_tier
                captured["image_base64"] = image_base64
                return target_schema(result="ok")

        skill.client = FakeClient()
        image_data = base64.b64encode(b"fake-png-bytes").decode("ascii")

        output = skill._invoke_llm(
            prompt="Judge this model",
            image_base64=image_data,
        )

        assert output.result == "ok"
        assert captured["prompt"] == "Judge this model"
        assert captured["image_base64"] == image_data
        assert captured["model_tier"] == ModelTier.FLASH

    def test_evaluator_skill_passes_image_and_uses_vision_prompt(self) -> None:
        brief = DesignBriefStrict(
            part_name="Test Part",
            part_type="bracket",
            description="A simple bracket",
            material={"name": "aluminum"},
            dimensions={},
        )
        evaluator = EvaluatorSkill(brief=brief)
        captured = {}

        def fake_invoke_llm(prompt, image_base64=None, model_tier=ModelTier.FLASH):
            captured["prompt"] = prompt
            captured["image_base64"] = image_base64
            captured["model_tier"] = model_tier
            return JudgeCritiqueOutput.model_validate({
                "overall_pass": True,
                "confidence": 0.9,
                "violations": [],
                "recommendations": [],
                "summary": "Looks valid",
            })

        evaluator._invoke_llm = Mock(side_effect=fake_invoke_llm)

        output = evaluator.execute(
            GeometryParametersOutput.model_validate({
                "bounding_box_mm": {"length_mm": 10.0, "width_mm": 10.0, "height_mm": 10.0},
                "features": [],
                "critical_dimensions": {},
                "material_notes": "",
                "confidence": 0.9,
            }),
            base64_image="dGVzdC1pbWFnZQ==",
        )

        assert output.confidence == 0.9
        assert captured["image_base64"] == "dGVzdC1pbWFnZQ=="
        assert captured["model_tier"] == ModelTier.PRO
        assert "VISUAL REVIEW INSTRUCTIONS" in captured["prompt"]

    def test_skill_invocation_result_includes_visual_payload(self) -> None:
        class FakeSkill(BaseSkill[DummyInput, DummyOutput]):
            def input_schema(self) -> Type[DummyInput]:
                return DummyInput

            def output_schema(self) -> Type[DummyOutput]:
                return DummyOutput

            def execute(self, input_data: DummyInput, image_base64: Optional[str] = None) -> DummyOutput:
                return DummyOutput(result="ok")

        skill = FakeSkill(name="FakeSkill")
        result = execute_skill_with_circuit_breaker(
            skill=skill,
            input_data=DummyInput(value="hello"),
            visual_payload_base64="data:image/png;base64,ZmFrZQ==",
        )

        assert isinstance(result, SkillInvocationResult)
        assert result.success is True
        assert result.visual_payload_base64 == "data:image/png;base64,ZmFrZQ=="
