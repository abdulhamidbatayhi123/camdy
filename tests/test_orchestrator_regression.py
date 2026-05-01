"""Regression tests for orchestrator control flow (parallel CAD + council guards)."""

from __future__ import annotations

from types import SimpleNamespace

import src.orchestrator as orchestrator_module
from src.agents.council import CouncilDeliberation
from src.models.design import DesignBrief, GeometricParameter, PlannerResponse
from src.models.evaluation import CandidateResult, CandidateScore, EvaluationReport, GeometryStats
from src.models.skills import (
    ExpertSkillCapsule,
    ExpertSkillSelection,
    SkillRouterResult,
    SkillRoutingPlan,
)
from src.models.synthesis import SynthesisPlan


class _UsageStub:
    def get_usage_summary(self) -> dict:
        return {}


class _PlannerStub(_UsageStub):
    def __init__(self, brief: DesignBrief, counter: dict[str, int]):
        self._brief = brief
        self._counter = counter

    def plan(self, user_prompt: str) -> PlannerResponse:
        self._counter["planner_calls"] += 1
        return PlannerResponse(needs_clarification=False, design_brief=self._brief)


class _EvaluatorStub(_UsageStub):
    def evaluate(
        self,
        brief: DesignBrief,
        candidates: list[CandidateResult],
        iteration: int,
    ) -> EvaluationReport:
        scores: list[CandidateScore] = []
        for candidate in candidates:
            execution_score = 10.0 if candidate.success else 0.0
            overall_score = 8.0 if candidate.success else 1.0
            scores.append(
                CandidateScore(
                    candidate_id=candidate.candidate_id,
                    execution_score=execution_score,
                    geometry_score=8.0 if candidate.success else 0.0,
                    constraint_score=8.0 if candidate.success else 0.0,
                    manufacturability_score=7.0 if candidate.success else 0.0,
                    overall_score=overall_score,
                    strengths=["executes"] if candidate.success else [],
                    weaknesses=[] if candidate.success else ["execution failed"],
                )
            )

        return EvaluationReport(
            iteration=iteration,
            candidate_scores=scores,
            is_converged=True,
            best_candidate_id=0,
            comparative_summary="candidate 0 is best",
            key_issues=[],
        )


class _SynthesizerStub(_UsageStub):
    def synthesize(self, report: EvaluationReport, iteration: int) -> SynthesisPlan:
        return SynthesisPlan(
            iteration=iteration + 1,
            best_approach_summary="keep candidate 0",
            actions=[],
            recommended_strategy="analytical",
            focus_areas=[],
        )


class _VisualInspectorStub:
    def inspect(self, cad_object, brief: DesignBrief):
        return SimpleNamespace(
            looks_correct=True,
            confidence=0.99,
            issues=[],
            model_dump_json=lambda indent=2: '{"looks_correct": true, "confidence": 0.99, "issues": []}',
        )


class _DimensionalVerifierStub:
    def verify(self, cad_object, brief: DesignBrief):
        return SimpleNamespace(
            all_within_tolerance=True,
            summary="all dimensions within tolerance",
            model_dump_json=lambda indent=2: '{"all_within_tolerance": true, "summary": "all dimensions within tolerance"}',
        )


class _CouncilNoConsensus:
    def deliberate(self, user_request: str, context: str = "", previous_brief=None, callback=None):
        if callback:
            callback("council review complete")
        return CouncilDeliberation(
            assessments=[],
            consensus_reached=False,
            unresolved_concerns=[],
            design_brief=None,
            questions_for_user=["Select target bore diameter"],
            council_summary="Need user decision",
        )


class _CouncilConsensus:
    def __init__(self, brief: DesignBrief):
        self._brief = brief

    def deliberate(self, user_request: str, context: str = "", previous_brief=None, callback=None):
        return CouncilDeliberation(
            assessments=[],
            consensus_reached=True,
            unresolved_concerns=[],
            design_brief=self._brief,
            questions_for_user=[],
            council_summary="Consensus reached",
        )


class _CamStub(_UsageStub):
    def plan_machining(self, *args, **kwargs):
        raise AssertionError("CAM planner should not run in cad_only tests")

    def generate_gcode(self, *args, **kwargs):
        raise AssertionError("CAM generator should not run in cad_only tests")

    def evaluate(self, *args, **kwargs):
        raise AssertionError("CAM evaluator should not run in cad_only tests")


class _UserMachineSetupStub:
    @staticmethod
    def load(path):
        return _UserMachineSetupStub.default_setup()

    @staticmethod
    def default_setup():
        return SimpleNamespace(
            machine=SimpleNamespace(
                name="TestMachine",
                travel_x=300.0,
                travel_y=200.0,
                travel_z=100.0,
                max_rpm=10000,
                max_feed=3000,
            )
        )


class _SkillRouterStub:
    def analyze(self, user_prompt: str, brief: DesignBrief, context: str = "") -> SkillRouterResult:
        return SkillRouterResult(
            routing_plan=SkillRoutingPlan(
                selected_skills=[
                    ExpertSkillSelection(
                        role="design_engineer",
                        reason="Default test routing",
                        priority=1,
                    )
                ],
                omitted_skills=[],
                routing_summary="test routing",
            ),
            capsules=[
                ExpertSkillCapsule(
                    role="design_engineer",
                    summary="Preserve dimensional intent from the brief.",
                    engineering_constraints=["Keep requested overall dimensions exact"],
                    verification_steps=["Check final bounding box against all major dimensions"],
                    cadquery_guidance=["Keep dimensions as top-level named parameters"],
                    confidence=0.9,
                )
            ],
            merged_summary="Preserve dimensional intent from the brief.",
            critical_constraints=["Keep requested overall dimensions exact"],
            critical_risks=["Axis swap risk"],
            verification_focus=["Check final bounding box against all major dimensions"],
            cadquery_focus=["Keep dimensions as top-level named parameters"],
        )

    def get_usage_summaries(self) -> list[dict]:
        return []


def _brief() -> DesignBrief:
    return DesignBrief(
        part_name="Test Plate",
        part_type="plate",
        description="simple plate",
        geometric_parameters=[
            GeometricParameter(name="width", value=50, unit="mm"),
            GeometricParameter(name="height", value=30, unit="mm"),
            GeometricParameter(name="thickness", value=5, unit="mm"),
        ],
    )


def _patch_common(
    monkeypatch,
    tmp_path,
    *,
    enable_council: bool,
    council_require_consensus: bool,
    num_candidates: int,
    enable_skill_router: bool = False,
):
    settings = SimpleNamespace(
        output_dir=tmp_path,
        rate_limit_delay=0,
        max_iterations=1,
        max_cam_iterations=1,
        execution_timeout=5,
        num_candidates=num_candidates,
        max_parallel_workers=4,
        enable_council=enable_council,
        council_require_consensus=council_require_consensus,
        enable_skill_router=enable_skill_router,
        max_skill_agents=3,
        max_skill_parallel_workers=3,
        skill_capsule_item_limit=6,
        skill_summary_max_chars=1800,
    )

    monkeypatch.setattr(orchestrator_module, "get_settings", lambda: settings)
    monkeypatch.setattr(orchestrator_module, "UserMachineSetup", _UserMachineSetupStub)
    monkeypatch.setattr(orchestrator_module, "VisualInspector", _VisualInspectorStub)
    monkeypatch.setattr(orchestrator_module, "DimensionalVerifier", _DimensionalVerifierStub)
    monkeypatch.setattr(orchestrator_module, "CAMPlannerAgent", _CamStub)
    monkeypatch.setattr(orchestrator_module, "CAMGeneratorAgent", _CamStub)
    monkeypatch.setattr(orchestrator_module, "CAMEvaluatorAgent", _CamStub)
    monkeypatch.setattr(orchestrator_module, "EvaluatorAgent", _EvaluatorStub)
    monkeypatch.setattr(orchestrator_module, "SynthesizerAgent", _SynthesizerStub)
    monkeypatch.setattr(orchestrator_module, "ExpertSkillRouter", _SkillRouterStub)


def test_parallel_candidates_follow_num_candidates(monkeypatch, tmp_path):
    brief = _brief()
    counters = {"planner_calls": 0}
    execution_log: list[str] = []

    _patch_common(
        monkeypatch,
        tmp_path,
        enable_council=False,
        council_require_consensus=False,
        num_candidates=3,
    )

    monkeypatch.setattr(
        orchestrator_module,
        "PlannerAgent",
        lambda: _PlannerStub(brief, counters),
    )
    monkeypatch.setattr(orchestrator_module, "ExpertCouncil", _CouncilNoConsensus)

    class _GeneratorStub:
        def __init__(self, strategy_name: str = "analytical", use_pro: bool = False):
            self.strategy_name = strategy_name

        def generate_design(self, brief: DesignBrief, synthesis_plan=None, expert_context=None, feedback=None):
            return SimpleNamespace(
                script="import cadquery as cq\nresult = cq.Workplane('XY').box(10, 10, 10)",
                explanation=f"strategy={self.strategy_name}",
            )

    def _execute_stub(script: str, candidate_id: int, strategy_name: str, explanation: str, timeout: int):
        execution_log.append(strategy_name)
        candidate = CandidateResult(
            candidate_id=candidate_id,
            strategy_name=strategy_name,
            success=True,
            script=script,
            explanation=explanation,
            geometry_stats=GeometryStats(
                bounding_box_x=10.0,
                bounding_box_y=10.0,
                bounding_box_z=10.0,
                volume=1000.0,
                is_valid_solid=True,
            ),
        )
        return SimpleNamespace(candidate_result=candidate, cad_object=object(), success=True)

    monkeypatch.setattr(orchestrator_module, "GeneratorAgent", _GeneratorStub)
    monkeypatch.setattr(orchestrator_module, "execute_script", _execute_stub)
    monkeypatch.setattr(
        orchestrator_module,
        "export_all",
        lambda cad_object, out_dir, base_name: {
            "step": str(out_dir / f"{base_name}.step"),
            "stl": str(out_dir / f"{base_name}.stl"),
        },
    )
    monkeypatch.setattr(orchestrator_module, "render_multi_view", lambda *args, **kwargs: [])

    orchestrator = orchestrator_module.Orchestrator()
    result = orchestrator.run("create a plate", run_id="run_parallel", pipeline_stage="cad_only")

    assert result.success is True
    assert len(execution_log) == 3
    assert set(execution_log) == {"analytical", "geometric", "conservative"}
    assert counters["planner_calls"] == 1
    assert (tmp_path / "run_parallel" / "iter1_candidates.json").exists()
    assert (tmp_path / "run_parallel" / "iter1_evaluation.json").exists()


def test_council_can_block_pipeline_when_consensus_required(monkeypatch, tmp_path):
    brief = _brief()
    counters = {"planner_calls": 0}

    _patch_common(
        monkeypatch,
        tmp_path,
        enable_council=True,
        council_require_consensus=True,
        num_candidates=1,
    )

    monkeypatch.setattr(
        orchestrator_module,
        "PlannerAgent",
        lambda: _PlannerStub(brief, counters),
    )
    monkeypatch.setattr(orchestrator_module, "ExpertCouncil", _CouncilNoConsensus)

    orchestrator = orchestrator_module.Orchestrator()
    result = orchestrator.run("create a plate", run_id="run_council_guard", pipeline_stage="cad_only")

    assert result.success is False
    assert result.error is not None
    assert "Council requires user decisions" in result.error
    assert counters["planner_calls"] == 0


def test_council_falls_back_to_planner_when_consensus_not_required(monkeypatch, tmp_path):
    brief = _brief()
    counters = {"planner_calls": 0}

    _patch_common(
        monkeypatch,
        tmp_path,
        enable_council=True,
        council_require_consensus=False,
        num_candidates=1,
    )

    monkeypatch.setattr(
        orchestrator_module,
        "PlannerAgent",
        lambda: _PlannerStub(brief, counters),
    )
    monkeypatch.setattr(orchestrator_module, "ExpertCouncil", _CouncilNoConsensus)

    class _GeneratorStub:
        def __init__(self, strategy_name: str = "analytical", use_pro: bool = False):
            self.strategy_name = strategy_name

        def generate_design(self, brief: DesignBrief, synthesis_plan=None, expert_context=None, feedback=None):
            return SimpleNamespace(
                script="import cadquery as cq\nresult = cq.Workplane('XY').box(5, 5, 5)",
                explanation=f"strategy={self.strategy_name}",
            )

    def _execute_stub(script: str, candidate_id: int, strategy_name: str, explanation: str, timeout: int):
        candidate = CandidateResult(
            candidate_id=candidate_id,
            strategy_name=strategy_name,
            success=True,
            script=script,
            explanation=explanation,
            geometry_stats=GeometryStats(
                bounding_box_x=5.0,
                bounding_box_y=5.0,
                bounding_box_z=5.0,
                volume=125.0,
                is_valid_solid=True,
            ),
        )
        return SimpleNamespace(candidate_result=candidate, cad_object=object(), success=True)

    monkeypatch.setattr(orchestrator_module, "GeneratorAgent", _GeneratorStub)
    monkeypatch.setattr(orchestrator_module, "execute_script", _execute_stub)
    monkeypatch.setattr(
        orchestrator_module,
        "export_all",
        lambda cad_object, out_dir, base_name: {
            "step": str(out_dir / f"{base_name}.step"),
            "stl": str(out_dir / f"{base_name}.stl"),
        },
    )
    monkeypatch.setattr(orchestrator_module, "render_multi_view", lambda *args, **kwargs: [])

    orchestrator = orchestrator_module.Orchestrator()
    result = orchestrator.run("create a plate", run_id="run_council_fallback", pipeline_stage="cad_only")

    assert result.success is True
    assert counters["planner_calls"] == 1


def test_skill_router_context_is_forwarded_to_generator(monkeypatch, tmp_path):
    brief = _brief()
    counters = {"planner_calls": 0, "skill_calls": 0, "expert_context": ""}

    _patch_common(
        monkeypatch,
        tmp_path,
        enable_council=False,
        council_require_consensus=False,
        num_candidates=1,
        enable_skill_router=True,
    )

    monkeypatch.setattr(
        orchestrator_module,
        "PlannerAgent",
        lambda: _PlannerStub(brief, counters),
    )
    monkeypatch.setattr(orchestrator_module, "ExpertCouncil", _CouncilNoConsensus)

    class _SkillRouterCallTrackingStub(_SkillRouterStub):
        def analyze(self, user_prompt: str, brief: DesignBrief, context: str = "") -> SkillRouterResult:
            counters["skill_calls"] += 1
            return super().analyze(user_prompt, brief, context)

    class _GeneratorStub:
        def __init__(self, strategy_name: str = "analytical", use_pro: bool = False):
            self.strategy_name = strategy_name

        def generate_design(self, brief: DesignBrief, synthesis_plan=None, expert_context=None, feedback=None):
            counters["expert_context"] = expert_context or ""
            return SimpleNamespace(
                script="import cadquery as cq\nresult = cq.Workplane('XY').box(8, 8, 8)",
                explanation=f"strategy={self.strategy_name}",
            )

    def _execute_stub(script: str, candidate_id: int, strategy_name: str, explanation: str, timeout: int):
        candidate = CandidateResult(
            candidate_id=candidate_id,
            strategy_name=strategy_name,
            success=True,
            script=script,
            explanation=explanation,
            geometry_stats=GeometryStats(
                bounding_box_x=8.0,
                bounding_box_y=8.0,
                bounding_box_z=8.0,
                volume=512.0,
                is_valid_solid=True,
            ),
        )
        return SimpleNamespace(candidate_result=candidate, cad_object=object(), success=True)

    monkeypatch.setattr(orchestrator_module, "ExpertSkillRouter", _SkillRouterCallTrackingStub)
    monkeypatch.setattr(orchestrator_module, "GeneratorAgent", _GeneratorStub)
    monkeypatch.setattr(orchestrator_module, "execute_script", _execute_stub)
    monkeypatch.setattr(
        orchestrator_module,
        "export_all",
        lambda cad_object, out_dir, base_name: {
            "step": str(out_dir / f"{base_name}.step"),
            "stl": str(out_dir / f"{base_name}.stl"),
        },
    )
    monkeypatch.setattr(orchestrator_module, "render_multi_view", lambda *args, **kwargs: [])

    orchestrator = orchestrator_module.Orchestrator()
    result = orchestrator.run("create a plate", run_id="run_skill_router", pipeline_stage="cad_only")

    assert result.success is True
    assert counters["planner_calls"] == 1
    assert counters["skill_calls"] == 1
    assert "Critical Constraints:" in counters["expert_context"]
    assert (tmp_path / "run_skill_router" / "skill_router_capsule.json").exists()
    assert (tmp_path / "run_skill_router" / "skill_router_context.txt").exists()
