"""Tests for Pydantic data models."""

import pytest
from src.models.design import (
    GeometricParameter, FunctionalRequirement,
    ManufacturingConstraint, DesignBrief,
)
from src.models.evaluation import (
    GeometryStats, CandidateResult, CandidateScore, EvaluationReport,
)
from src.models.synthesis import ImprovementAction, SynthesisPlan


class TestDesignModels:
    """Test the design pipeline data models."""

    def test_geometric_parameter(self):
        param = GeometricParameter(name="diameter", value=20.0, unit="mm")
        assert param.name == "diameter"
        assert param.value == 20.0
        assert param.unit == "mm"
        assert param.tolerance is None

    def test_geometric_parameter_with_tolerance(self):
        param = GeometricParameter(
            name="bore", value=8.0, unit="mm", tolerance=0.05
        )
        assert param.tolerance == 0.05

    def test_functional_requirement(self):
        req = FunctionalRequirement(
            description="Must transmit rotational motion",
            priority="required"
        )
        assert req.priority == "required"

    def test_manufacturing_constraint(self):
        con = ManufacturingConstraint(
            constraint_type="min_wall_thickness",
            description="Minimum wall thickness for CNC",
            value=1.5,
            unit="mm",
        )
        assert con.constraint_type == "min_wall_thickness"

    def test_design_brief_creation(self):
        brief = DesignBrief(
            part_name="Spur Gear",
            part_type="gear",
            description="A standard spur gear for power transmission",
            geometric_parameters=[
                GeometricParameter(name="num_teeth", value=20, unit="count"),
                GeometricParameter(name="module", value=2.0, unit="mm"),
                GeometricParameter(name="face_width", value=10.0, unit="mm"),
            ],
        )
        assert brief.part_name == "Spur Gear"
        assert len(brief.geometric_parameters) == 3

    def test_design_brief_get_param(self):
        brief = DesignBrief(
            part_name="Test",
            part_type="gear",
            description="Test part",
            geometric_parameters=[
                GeometricParameter(name="module", value=2.0, unit="mm"),
                GeometricParameter(name="bore_diameter", value=8.0, unit="mm"),
            ],
        )
        assert brief.get_param("module") == 2.0
        assert brief.get_param("bore_diameter") == 8.0
        assert brief.get_param("nonexistent") is None

    def test_design_brief_serialization(self):
        brief = DesignBrief(
            part_name="Gear",
            part_type="gear",
            description="Test",
            geometric_parameters=[
                GeometricParameter(name="teeth", value=20, unit="count"),
            ],
        )
        json_str = brief.model_dump_json()
        restored = DesignBrief.model_validate_json(json_str)
        assert restored.part_name == brief.part_name
        assert len(restored.geometric_parameters) == 1


class TestEvaluationModels:
    """Test evaluation result models."""

    def test_geometry_stats(self):
        stats = GeometryStats(
            bounding_box_x=40.0,
            bounding_box_y=40.0,
            bounding_box_z=10.0,
            volume=5000.0,
            is_valid_solid=True,
        )
        assert stats.bounding_box_z == 10.0
        assert stats.is_valid_solid

    def test_candidate_result_success(self):
        result = CandidateResult(
            candidate_id=0,
            strategy_name="analytical",
            success=True,
            script="import cadquery as cq\nresult = cq.Workplane('XY').box(10,10,10)",
            explanation="Simple box",
        )
        assert result.success
        assert result.error_message is None

    def test_candidate_result_failure(self):
        result = CandidateResult(
            candidate_id=1,
            strategy_name="geometric",
            success=False,
            error_message="SyntaxError: invalid syntax",
            script="invalid python",
        )
        assert not result.success
        assert "SyntaxError" in result.error_message

    def test_evaluation_report(self):
        report = EvaluationReport(
            iteration=1,
            candidate_scores=[
                CandidateScore(
                    candidate_id=0,
                    execution_score=10,
                    geometry_score=8,
                    constraint_score=7,
                    manufacturability_score=6,
                    overall_score=7.8,
                    strengths=["Clean code"],
                    weaknesses=["Missing fillet"],
                ),
            ],
            is_converged=True,
            best_candidate_id=0,
            comparative_summary="Candidate 0 is the best.",
        )
        assert report.is_converged
        assert report.best_candidate_id == 0


class TestSynthesisModels:
    """Test synthesis plan models."""

    def test_improvement_action(self):
        action = ImprovementAction(
            action_type="correct",
            source_candidate_id=0,
            description="Fix bore diameter from 10mm to 8mm",
            priority=1,
        )
        assert action.action_type == "correct"
        assert action.priority == 1

    def test_synthesis_plan(self):
        plan = SynthesisPlan(
            iteration=2,
            best_approach_summary="Use analytical approach from candidate 0",
            actions=[
                ImprovementAction(
                    action_type="retain",
                    source_candidate_id=0,
                    description="Keep the involute tooth profile",
                ),
                ImprovementAction(
                    action_type="correct",
                    source_candidate_id=0,
                    description="Fix bore diameter",
                ),
            ],
            recommended_strategy="analytical",
            focus_areas=["tooth geometry", "bore accuracy"],
        )
        assert plan.iteration == 2
        assert len(plan.actions) == 2
        assert "analytical" == plan.recommended_strategy
