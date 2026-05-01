"""Main Orchestrator — Implements DUAL ReAct (Reason-Act) loops.

Controls the full CAD-CAM pipeline with TWO iterative loops:

CAD Loop:
  1. PLAN:       User prompt → Planner Agent → DesignBrief
  2. GENERATE:   DesignBrief → N Generator Agents → N CadQuery scripts
  3. EXECUTE:    N scripts → CAD Executor → N CandidateResults
  4. EVALUATE:   N CandidateResults → Evaluator Agent → EvaluationReport
  5. CHECK:      If converged → CAM loop. Else:
  6. SYNTHESIZE: EvaluationReport → Synthesizer Agent → SynthesisPlan
  7. LOOP:       Feed SynthesisPlan back to step 2

CAM Loop:
  8. CAM PLAN:     Final model → CAM Planner → MachiningStrategy
  9. CAM GENERATE: Strategy → CAM Generator → G-code
 10. CAM EVALUATE: G-code → CAM Evaluator → CAMEvaluationReport
 11. CHECK:        If valid → output. Else:
 12. CAM IMPROVE:  Issues → CAMImprovementPlan → back to step 8
"""

from __future__ import annotations
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Optional

from src.config import get_settings
from src.agents.planner import PlannerAgent
from src.agents.generator import GeneratorAgent, get_candidate_strategies
from src.agents.evaluator import EvaluatorAgent
from src.agents.synthesizer import SynthesizerAgent
from src.agents.council import ExpertCouncil, CouncilDeliberation
from src.agents.skill_router import ExpertSkillRouter
from src.agents.inspector import VisualInspector, DimensionalVerifier
from src.agents.cam_planner import CAMPlannerAgent
from src.agents.cam_generator import CAMGeneratorAgent
from src.agents.cam_evaluator import CAMEvaluatorAgent
from src.agents.flow_skills import ManufacturingInput, ManufacturingSkill
from src.cad.executor import execute_script, ExecutionResult
from src.cad.exporter import export_all
from src.cad.renderer import render_multi_view
from src.cad.features import extract_features, ExtractedFeatures
from src.cam.gcode import validate_gcode, save_gcode
from src.cam.simulator import simulate_gcode, SimulationResult
from src.cam.machine import UserMachineSetup
from src.models.design import DesignBrief
from src.models.evaluation import CandidateResult, EvaluationReport, GeometryStats
from src.models.flow_skill import GeometryParametersOutput, MachineConstraints, ToolpathStrategyOutput, execute_skill_with_circuit_breaker
from src.models.synthesis import SynthesisPlan
from src.models.cam import CAMImprovementPlan
from src.models.skills import SkillRouterResult

logger = logging.getLogger(__name__)


@dataclass
class RunEvent:
    """An event emitted during a pipeline run for real-time updates."""
    stage: str
    message: str
    iteration: int = 0
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class RunResult:
    """Final result of a complete pipeline run."""
    success: bool
    run_id: str
    total_cad_iterations: int
    total_cam_iterations: int
    total_time_seconds: float
    
    # Pipeline outputs
    design_brief: Optional[DesignBrief] = None
    best_candidate: Optional[CandidateResult] = None
    evaluation_report: Optional[EvaluationReport] = None
    
    # Generated files
    output_files: dict[str, str] = field(default_factory=dict)
    gcode: Optional[str] = None
    toolpath_strategy: Optional[dict[str, Any]] = None
    toolpath_strategy_file: Optional[str] = None
    
    # Agent usage
    usage_summary: list[dict[str, Any]] = field(default_factory=list)
    
    # Internal runtime state
    cad_object: Any = None
    visual_payload_base64: Optional[str] = None

    # Errors
    error: Optional[str] = None


class Orchestrator:
    """Main pipeline orchestrator implementing DUAL ReAct loops.
    
    Coordinates CAD agents + CAM agents to produce manufacturable
    designs from natural language prompts.
    """
    
    def __init__(
        self,
        event_callback: Optional[Callable[[RunEvent], None]] = None,
        runtime_overrides: Optional[dict[str, Any]] = None,
    ):
        base_settings = get_settings()
        if runtime_overrides:
            if hasattr(base_settings, "model_copy"):
                self.settings = base_settings.model_copy(update=runtime_overrides)
            else:
                merged = dict(getattr(base_settings, "__dict__", {}))
                merged.update(runtime_overrides)
                self.settings = SimpleNamespace(**merged)
        else:
            self.settings = base_settings
        self.event_callback = event_callback or (lambda e: None)
        
        # CAD agents
        self.planner = PlannerAgent()
        self.council = ExpertCouncil()
        self.skill_router: Optional[ExpertSkillRouter] = None
        if self.settings.enable_skill_router:
            self.skill_router = ExpertSkillRouter()
        self.evaluator = EvaluatorAgent()
        self.synthesizer = SynthesizerAgent()
        
        # Autonomous self-testing
        self.visual_inspector = VisualInspector()
        self.dimensional_verifier = DimensionalVerifier()
        
        # CAM agents
        self.cam_planner = CAMPlannerAgent()
        self.cam_generator = CAMGeneratorAgent()
        self.cam_evaluator = CAMEvaluatorAgent()
        
        # Machine setup (load user's machine profile or use defaults)
        machine_path = self.settings.output_dir / "machine_setup.json"
        self.machine_setup = UserMachineSetup.load(machine_path) if machine_path.exists() else UserMachineSetup.default_setup()
        
    def _emit(self, stage: str, message: str, iteration: int = 0, **data):
        event = RunEvent(stage=stage, message=message, iteration=iteration, data=data)
        self.event_callback(event)
        logger.info(f"[Orchestrator] {stage}: {message}")
    
    def _rate_limit_pause(self):
        """Pause between API calls to respect rate limits (configurable)."""
        delay = getattr(self.settings, "rate_limit_delay", 0)
        if delay > 0:
            logger.info(f"[Orchestrator] Rate-limit pause: {delay}s")
            time.sleep(delay)

    def _time_budget_exceeded(self, started_at: float, budget_seconds: int) -> bool:
        """Return True when elapsed time has crossed budget_seconds."""
        if budget_seconds <= 0:
            return False
        return (time.time() - started_at) > budget_seconds

    def _run_candidate_job(
        self,
        brief: DesignBrief,
        candidate_id: int,
        strategy_name: str,
        synthesis_plan: Optional[SynthesisPlan],
        expert_context: Optional[str],
        previous_error: Optional[str],
    ) -> ExecutionResult:
        """Generate and execute one CAD candidate."""
        generator = GeneratorAgent(strategy_name=strategy_name, use_pro=False)

        try:
            generated = generator.generate_design(
                brief,
                synthesis_plan=synthesis_plan,
                expert_context=expert_context,
                feedback=previous_error,
            )
        except Exception as exc:
            logger.warning(
                f"[Orchestrator] Candidate {candidate_id} ({strategy_name}) generation failed: {exc}"
            )
            failed_candidate = CandidateResult(
                candidate_id=candidate_id,
                strategy_name=strategy_name,
                success=False,
                error_message=f"Generator failed: {exc}",
                script="# Generation failed before script output",
                explanation=f"Strategy={strategy_name}",
            )
            return ExecutionResult(candidate_result=failed_candidate, cad_object=None)

        return execute_script(
            script=generated.script,
            candidate_id=candidate_id,
            strategy_name=strategy_name,
            explanation=generated.explanation,
            timeout=self.settings.execution_timeout,
        )

    @staticmethod
    def _pick_best_execution_result(
        execution_results: list[ExecutionResult],
        best_candidate_id: Optional[int],
    ) -> Optional[ExecutionResult]:
        """Choose the best execution result using evaluator preference with safe fallback."""
        if not execution_results:
            return None

        if best_candidate_id is not None:
            for result in execution_results:
                if result.candidate_result.candidate_id == best_candidate_id:
                    return result

        successful = [result for result in execution_results if result.success]
        if successful:
            return successful[0]

        return execution_results[0]
    
    def run(
        self,
        user_prompt: str,
        run_id: str,
        design_brief: Optional[DesignBrief] = None,
        pipeline_stage: str = "full",
        resume_state: Optional[RunResult] = None,
        machine_constraints: Optional[dict[str, Any]] = None,
        enable_flow_cam_planning: bool = False,
    ) -> RunResult:
        """Run the full multi-agent CAD-CAM pipeline.
        
        Args:
            user_prompt: The user's natural language request
            run_id: Unique identifier for this run
            design_brief: Pre-parsed brief if already available
            pipeline_stage: "full", "cad_only", "cam_only", or "cam_strategy_only"
            resume_state: Previous RunResult to resume from (for cam_only)
            machine_constraints: Optional explicit machine constraints override for Flow CAM planning
            enable_flow_cam_planning: If True, run ManufacturingSkill before deterministic CAM loop
        """
        self.run_id = run_id
        output_dir = self.settings.output_dir / run_id
        output_dir.mkdir(parents=True, exist_ok=True)
        start_time = time.time()
        
        try:
            return self._run_pipeline(
                user_prompt,
                run_id,
                output_dir,
                start_time,
                design_brief,
                pipeline_stage,
                resume_state,
                machine_constraints,
                enable_flow_cam_planning,
            )
        except Exception as e:
            logger.error(f"[Orchestrator] Pipeline failed: {e}", exc_info=True)
            self._emit("error", f"Pipeline failed: {e}")
            return RunResult(
                success=False,
                run_id=run_id,
                total_cad_iterations=0,
                total_cam_iterations=0,
                total_time_seconds=time.time() - start_time,
                error=str(e),
            )
    
    def _run_pipeline(
        self, 
        user_prompt: Optional[str], 
        run_id: str,
        output_dir: Path,
        start_time: float,
        design_brief: Optional[DesignBrief] = None,
        pipeline_stage: str = "full",
        resume_state: Optional[RunResult] = None,
        machine_constraints: Optional[dict[str, Any]] = None,
        enable_flow_cam_planning: bool = False,
    ) -> RunResult:
        # ────────────────────────────────────────────────────────────────
        # STAGE 1: PLANNING (Expert Council or Direct Brief)
        # ────────────────────────────────────────────────────────────────
        def _plan_with_planner() -> DesignBrief:
            self._emit("planning", "Analyzing design requirements...")
            plan_res = self.planner.plan(user_prompt)
            if plan_res.needs_clarification:
                raise ValueError(
                    f"Planner needs clarification: {plan_res.clarification_question}"
                )
            if not plan_res.design_brief:
                raise ValueError("Planner did not return a design brief")
            return plan_res.design_brief

        if design_brief:
            self._emit("planning", "Using provided design brief...")
            brief = design_brief
        elif pipeline_stage in ("full", "cad_only"):
            if self.settings.enable_council:
                self._emit("council", "Expert Council deliberating design constraints...")
                try:
                    deliberation = self.council.deliberate(
                        user_request=user_prompt or "",
                        callback=lambda msg: self._emit("council", msg),
                    )
                    (output_dir / "council_deliberation.json").write_text(
                        deliberation.model_dump_json(indent=2),
                        encoding="utf-8",
                    )

                    if deliberation.consensus_reached and deliberation.design_brief:
                        brief = deliberation.design_brief
                        self._emit("council", "Council consensus reached. Using council design brief.")
                    else:
                        preview_questions = "; ".join(deliberation.questions_for_user[:3])
                        if self.settings.council_require_consensus:
                            detail = preview_questions or "Council reported unresolved engineering concerns"
                            raise ValueError(
                                "Council requires user decisions before CAD generation: "
                                f"{detail}"
                            )
                        self._emit("council", "Council unresolved concerns; falling back to planner.")
                        brief = _plan_with_planner()
                except Exception as exc:
                    if self.settings.council_require_consensus:
                        raise
                    self._emit(
                        "council",
                        f"Council failed ({str(exc)[:160]}). Falling back to planner.",
                    )
                    brief = _plan_with_planner()
            else:
                self._emit("council", "Expert Council disabled by configuration")
                brief = _plan_with_planner()
        else:
            raise ValueError(f"Pipeline stage {pipeline_stage} requires a design_brief")

        skill_router_result: Optional[SkillRouterResult] = None
        expert_context: Optional[str] = None
        if self.settings.enable_skill_router and pipeline_stage in ("full", "cad_only"):
            self._emit("skills", "Routing expert skills and building engineering capsule...")
            try:
                if self.skill_router is None:
                    self.skill_router = ExpertSkillRouter()

                skill_router_result = self.skill_router.analyze(user_prompt or "", brief)
                expert_context = skill_router_result.to_context_block()

                (output_dir / "skill_router_capsule.json").write_text(
                    skill_router_result.model_dump_json(indent=2),
                    encoding="utf-8",
                )
                (output_dir / "skill_router_context.txt").write_text(
                    expert_context,
                    encoding="utf-8",
                )

                self._emit(
                    "skills",
                    (
                        "Skill capsule ready: "
                        f"{len(skill_router_result.routing_plan.selected_skills)} experts, "
                        f"{len(skill_router_result.critical_constraints)} constraints, "
                        f"{len(skill_router_result.critical_risks)} risks"
                    ),
                    selected_skills=[
                        item.role for item in skill_router_result.routing_plan.selected_skills
                    ],
                )
            except Exception as exc:
                self._emit(
                    "skills",
                    f"Skill routing failed; continuing without skill capsule: {str(exc)[:180]}",
                )
                expert_context = None

        self._emit(
            "planning", 
            f"Extracted: {brief.part_name} with {len(brief.geometric_parameters)} params",
            brief=brief.model_dump(),
        )
        
        (output_dir / "design_brief.json").write_text(
            brief.model_dump_json(indent=2), encoding="utf-8"
        )
        
        # ────────────────────────────────────────────────────────────────
        # CAD REACT LOOP (with autonomous self-testing)
        # ────────────────────────────────────────────────────────────────
        synthesis_plan: Optional[SynthesisPlan] = None
        best_candidate: Optional[CandidateResult] = None
        best_cad_object: Any = None
        best_visual_payload: Optional[str] = None
        best_geometry: Optional[GeometryStats] = None
        final_report: Optional[EvaluationReport] = None
        cad_iteration = 0
        
        if pipeline_stage in ("cam_only", "cam_strategy_only"):
            if not resume_state or not resume_state.best_candidate:
                raise ValueError("Cannot run cam_only/cam_strategy_only without a valid resume_state from CAD phase")
            best_candidate = resume_state.best_candidate
            best_cad_object = resume_state.cad_object
            best_geometry = best_candidate.geometry_stats
            cad_iteration = resume_state.total_cad_iterations
            best_visual_payload = resume_state.visual_payload_base64
            self._emit("cam", "Resuming from completed CAD phase...")
        else:
            previous_error: Optional[str] = None
            total_budget = int(getattr(self.settings, "total_run_time_budget_seconds", 900))
            iter_budget = int(getattr(self.settings, "cad_iteration_time_budget_seconds", 180))

            for iteration in range(1, self.settings.max_iterations + 1):
                cad_iteration = iteration
                iteration_started = time.time()

                if self._time_budget_exceeded(start_time, total_budget):
                    self._emit(
                        "timeout",
                        (
                            "Total run time budget exceeded before CAD iteration "
                            f"{iteration}; stopping CAD loop"
                        ),
                        iteration=iteration,
                    )
                    break

                preferred_strategy = (
                    synthesis_plan.recommended_strategy if synthesis_plan else None
                )
                strategies = get_candidate_strategies(
                    self.settings.num_candidates,
                    preferred_strategy=preferred_strategy,
                )
                workers = min(len(strategies), self.settings.max_parallel_workers)

                self._emit(
                    "generating",
                    f"Iteration {iteration}: Generating {len(strategies)} candidates in parallel...",
                    iteration=iteration,
                    strategies=strategies,
                )

                self._emit(
                    "executing",
                    "Executing candidate scripts in sandbox...",
                    iteration=iteration,
                )

                execution_results: list[ExecutionResult] = []
                future_meta: dict[Any, tuple[int, str]] = {}

                with ThreadPoolExecutor(max_workers=workers) as pool:
                    for candidate_id, strategy_name in enumerate(strategies):
                        future = pool.submit(
                            self._run_candidate_job,
                            brief,
                            candidate_id,
                            strategy_name,
                            synthesis_plan,
                            expert_context,
                            previous_error,
                        )
                        future_meta[future] = (candidate_id, strategy_name)

                    for future in as_completed(future_meta):
                        candidate_id, strategy_name = future_meta[future]
                        try:
                            execution_results.append(future.result())
                        except Exception as exc:
                            logger.error(
                                "[Orchestrator] Candidate %s (%s) crashed: %s",
                                candidate_id,
                                strategy_name,
                                exc,
                            )
                            failed = CandidateResult(
                                candidate_id=candidate_id,
                                strategy_name=strategy_name,
                                success=False,
                                error_message=f"Candidate crashed: {exc}",
                                script="# Candidate crashed before execution",
                                explanation="",
                            )
                            execution_results.append(
                                ExecutionResult(candidate_result=failed, cad_object=None)
                            )

                execution_results.sort(key=lambda r: r.candidate_result.candidate_id)
                candidates = [r.candidate_result for r in execution_results]

                (output_dir / f"iter{iteration}_candidates.json").write_text(
                    json.dumps([c.model_dump() for c in candidates], indent=2),
                    encoding="utf-8",
                )

                iter_dir = output_dir / f"iter{iteration}"
                iter_dir.mkdir(parents=True, exist_ok=True)
                for candidate in candidates:
                    if candidate.success:
                        continue
                    candidate_dir = iter_dir / f"candidate_{candidate.candidate_id}"
                    candidate_dir.mkdir(parents=True, exist_ok=True)
                    (candidate_dir / "failed_script.py").write_text(
                        candidate.script or "",
                        encoding="utf-8",
                    )
                    (candidate_dir / "execution_error.txt").write_text(
                        candidate.error_message or "Unknown error",
                        encoding="utf-8",
                    )

                self._emit(
                    "evaluating",
                    f"Iteration {iteration}: Evaluating candidate batch...",
                    iteration=iteration,
                )
                self._rate_limit_pause()

                report = self.evaluator.evaluate(brief, candidates, iteration)
                final_report = report
                (output_dir / f"iter{iteration}_evaluation.json").write_text(
                    report.model_dump_json(indent=2),
                    encoding="utf-8",
                )

                best_exec_result = self._pick_best_execution_result(
                    execution_results,
                    report.best_candidate_id,
                )
                if best_exec_result is not None:
                    best_candidate = best_exec_result.candidate_result
                    if best_exec_result.success and best_exec_result.cad_object is not None:
                        best_cad_object = best_exec_result.cad_object
                        best_geometry = best_candidate.geometry_stats
                        best_visual_payload = getattr(best_exec_result, "visual_snapshot", None)

                        if best_visual_payload:
                            self._emit(
                                "visual",
                                "Visual snapshot ready for frontend streaming",
                                iteration=iteration,
                                visual_payload_base64=best_visual_payload,
                            )
                        
                        # Real-time 3D Streaming (Task 1)
                        try:
                            import io
                            import base64
                            import cadquery as cq
                            stl_buffer = io.BytesIO()
                            cq.exporters.export(best_cad_object, stl_buffer, exportType="STL")
                            stl_b64 = base64.b64encode(stl_buffer.getvalue()).decode("utf-8")
                            self._emit(
                                "visual_3d",
                                "Intermediate 3D geometry available",
                                iteration=iteration,
                                stl_b64=stl_b64,
                            )
                        except Exception as stl_err:
                            logger.warning(f"[Orchestrator] Real-time STL export failed: {stl_err}")

                if best_candidate and best_candidate.success and best_cad_object is not None:
                    try:
                        cad_exports = export_all(
                            best_cad_object,
                            iter_dir,
                            f"candidate_{best_candidate.candidate_id}",
                        )
                        best_candidate.step_file = str(cad_exports.get("step", ""))
                        best_candidate.stl_file = str(cad_exports.get("stl", ""))

                        preview_paths = render_multi_view(
                            best_cad_object,
                            iter_dir,
                            f"candidate_{best_candidate.candidate_id}",
                        )
                        if preview_paths:
                            best_candidate.preview_file = str(preview_paths[0])
                    except Exception as exc:
                        logger.warning(f"[Orchestrator] Export failed: {exc}")

                    try:
                        self._emit(
                            "inspection",
                            "📐 Dimensional Verifier is measuring best candidate...",
                            iteration=iteration,
                        )
                        dim_result = self.dimensional_verifier.verify(best_cad_object, brief)
                        if dim_result.all_within_tolerance:
                            self._emit(
                                "inspection",
                                f"✅ Dimensions PASS: {dim_result.summary}",
                                iteration=iteration,
                            )
                        else:
                            self._emit(
                                "inspection",
                                f"⚠️ Dimensions Warning: {dim_result.summary}",
                                iteration=iteration,
                            )
                    except Exception as exc:
                        logger.warning(f"[Orchestrator] Dimensional check failed: {exc}")

                if report.is_converged and best_candidate and best_candidate.success:
                    self._emit(
                        "converged",
                        f"CAD converged at iteration {iteration} (candidate {best_candidate.candidate_id})",
                        iteration=iteration,
                    )
                    break

                if iteration < self.settings.max_iterations:
                    self._emit(
                        "synthesizing",
                        f"Iteration {iteration}: Building synthesis plan for next round...",
                        iteration=iteration,
                    )
                    self._rate_limit_pause()
                    synthesis_plan = self.synthesizer.synthesize(report, iteration)
                    (output_dir / f"iter{iteration}_synthesis.json").write_text(
                        synthesis_plan.model_dump_json(indent=2),
                        encoding="utf-8",
                    )

                if report.key_issues:
                    previous_error = "; ".join(report.key_issues[:3])
                elif best_candidate and not best_candidate.success:
                    previous_error = best_candidate.error_message
                else:
                    previous_error = None

                iteration_elapsed = time.time() - iteration_started
                if iteration_elapsed > iter_budget:
                    self._emit(
                        "performance",
                        (
                            f"CAD iteration {iteration} exceeded time budget: "
                            f"{iteration_elapsed:.1f}s > {iter_budget}s"
                        ),
                        iteration=iteration,
                    )
        
            # ── POST-LOOP: Final Self-Testing ──────────────────────────────
            if best_candidate and best_candidate.success and best_cad_object is not None:
                # Visual Inspection (final, after loop)
                try:
                    self._emit("inspection", "👁️ Visual Inspector examining final model...")
                    visual_result = self.visual_inspector.inspect(best_cad_object, brief)
                
                    (output_dir / "visual_inspection.json").write_text(
                        visual_result.model_dump_json(indent=2), encoding="utf-8"
                    )
                
                    if visual_result.looks_correct:
                        self._emit("inspection", 
                            f"✅ Visual inspection PASSED (confidence: {visual_result.confidence:.0%})")
                    else:
                        self._emit("inspection",
                            f"⚠️ Visual issues: {', '.join(i.what for i in visual_result.issues[:3])}")
                except Exception as e:
                    logger.warning(f"[Orchestrator] Visual inspection failed: {e}")
                    self._emit("inspection", f"Visual inspection skipped: {str(e)[:100]}")
            
                # Final dimensional check
                try:
                    dim_result = self.dimensional_verifier.verify(best_cad_object, brief)
                    (output_dir / "dimensional_verification.json").write_text(
                        dim_result.model_dump_json(indent=2), encoding="utf-8"
                    )
                    self._emit("inspection", f"📐 Final dimensions: {dim_result.summary}")
                except Exception as e:
                    logger.warning(f"[Orchestrator] Final dimensional check failed: {e}")
        
        # ── EARLY RETURN FOR CAD_ONLY ──────────────────────────────────
        if pipeline_stage == "cad_only" or not (best_candidate and best_candidate.success):
            success = True if best_candidate and best_candidate.success else False
            msg = "CAD generation complete. Ready for CAM." if success else "CAD generation FAILED after all iterations."
            self._emit(
                "done",
                msg,
                step_file=best_candidate.step_file if (best_candidate and success) else None,
            )
            
            return RunResult(
                success=success,
                run_id=run_id,
                total_cad_iterations=cad_iteration,
                total_cam_iterations=0,
                total_time_seconds=time.time() - start_time,
                output_files={
                    "step": best_candidate.step_file if (best_candidate and success) else None,
                    "stl": best_candidate.stl_file if (best_candidate and success) else None,
                },
                cad_object=best_cad_object,
                visual_payload_base64=best_visual_payload,
                error=best_candidate.error_message if (best_candidate and not success) else None
            )

        # ────────────────────────────────────────────────────────────────
        # CAM REACT LOOP
        # ────────────────────────────────────────────────────────────────
        gcode_content = None
        output_files: dict[str, str] = {}
        cam_iteration = 0
        toolpath_strategy_output: Optional[ToolpathStrategyOutput] = None
        toolpath_strategy_file: Optional[str] = None
        
        if best_candidate and best_candidate.success and best_geometry:
            if pipeline_stage == "cam_strategy_only" or enable_flow_cam_planning:
                machine_profile = self._resolve_machine_constraints(machine_constraints)
                flow_geometry = self._build_flow_geometry_input(best_geometry)
                manufacturing_input = ManufacturingInput(
                    geometry=flow_geometry,
                    machine=machine_profile,
                )

                self._emit("cam_strategy", "Planning structured CAM toolpath strategy...")
                manufacturing_skill = ManufacturingSkill(max_retries=3)
                strategy_result = execute_skill_with_circuit_breaker(
                    skill=manufacturing_skill,
                    input_data=manufacturing_input,
                    timeout_seconds=self.settings.execution_timeout,
                )

                if not strategy_result.success or not strategy_result.output:
                    raise ValueError("ManufacturingSkill did not return a valid toolpath strategy")

                toolpath_strategy_output = ToolpathStrategyOutput(**strategy_result.output)
                strategy_path = output_dir / "cam_toolpath_strategy.json"
                strategy_path.write_text(
                    toolpath_strategy_output.model_dump_json(indent=2),
                    encoding="utf-8",
                )
                toolpath_strategy_file = str(strategy_path)
                output_files["toolpath_strategy"] = toolpath_strategy_file

                self._emit(
                    "cam_strategy",
                    "Structured CAM strategy ready",
                    operations=len(toolpath_strategy_output.operations),
                    estimated_machining_time_min=toolpath_strategy_output.estimated_machining_time_min,
                    safety_check_passed=toolpath_strategy_output.safety_check_passed,
                    toolpath_strategy=toolpath_strategy_output.model_dump(),
                )

                if not toolpath_strategy_output.safety_check_passed:
                    self._emit(
                        "cam_strategy",
                        "CAM strategy failed safety gate. Halting before G-code generation.",
                    )
                    return RunResult(
                        success=False,
                        run_id=run_id,
                        total_cad_iterations=cad_iteration,
                        total_cam_iterations=0,
                        total_time_seconds=time.time() - start_time,
                        design_brief=brief,
                        best_candidate=best_candidate,
                        evaluation_report=final_report,
                        output_files=output_files,
                        usage_summary=[],
                        visual_payload_base64=best_visual_payload,
                        toolpath_strategy=toolpath_strategy_output.model_dump(),
                        toolpath_strategy_file=toolpath_strategy_file,
                        error="Flow CAM safety check failed",
                    )

                if pipeline_stage == "cam_strategy_only":
                    self._emit("done", "CAM strategy generation complete")
                    return RunResult(
                        success=True,
                        run_id=run_id,
                        total_cad_iterations=cad_iteration,
                        total_cam_iterations=0,
                        total_time_seconds=time.time() - start_time,
                        design_brief=brief,
                        best_candidate=best_candidate,
                        evaluation_report=final_report,
                        output_files=output_files,
                        usage_summary=[],
                        visual_payload_base64=best_visual_payload,
                        toolpath_strategy=toolpath_strategy_output.model_dump(),
                        toolpath_strategy_file=toolpath_strategy_file,
                    )

            total_budget = int(getattr(self.settings, "total_run_time_budget_seconds", 900))
            if self._time_budget_exceeded(start_time, total_budget):
                self._emit(
                    "timeout",
                    "Skipping CAM due to total run time budget exhaustion",
                )
                return RunResult(
                    success=best_candidate is not None and best_candidate.success,
                    run_id=run_id,
                    total_cad_iterations=cad_iteration,
                    total_cam_iterations=0,
                    total_time_seconds=time.time() - start_time,
                    design_brief=brief,
                    best_candidate=best_candidate,
                    evaluation_report=final_report,
                    output_files={
                        "step": best_candidate.step_file if best_candidate else None,
                        "stl": best_candidate.stl_file if best_candidate else None,
                    },
                    visual_payload_base64=best_visual_payload,
                    toolpath_strategy=toolpath_strategy_output.model_dump() if toolpath_strategy_output else None,
                    toolpath_strategy_file=toolpath_strategy_file,
                    usage_summary=[],
                )

            # ── FEATURE EXTRACTION ─────────────────────────────────────
            extracted_features = None
            if best_cad_object is not None:
                self._emit("features", "Extracting geometric features for CAM...")
                extracted_features = extract_features(best_cad_object)
                self._emit(
                    "features",
                    f"Features: {extracted_features.summary()}",
                    features=extracted_features.to_dict(),
                )
                (output_dir / "features.json").write_text(
                    json.dumps(extracted_features.to_dict(), indent=2, default=str),
                    encoding="utf-8",
                )
            
            self._emit("cam", "Starting CAM pipeline...")
            
            try:
                gcode_content, cam_iteration = self._run_cam_loop(
                    brief, best_geometry, output_dir, extracted_features
                )
                
                output_files["gcode"] = str(output_dir / "toolpath.nc")
                if best_candidate.stl_file:
                    output_files["stl"] = best_candidate.stl_file
                if best_candidate.step_file:
                    output_files["step"] = best_candidate.step_file
                    
            except Exception as e:
                logger.error(f"[Orchestrator] CAM pipeline failed: {e}", exc_info=True)
                self._emit("error", f"CAM pipeline error: {e}")
        
        # ── Collect usage stats ─────────────────────────────────────────
        agents = [self.planner, self.evaluator, self.synthesizer, self.cam_planner, self.cam_evaluator]
        usage = [a.get_usage_summary() for a in agents]
        if self.skill_router is not None:
            usage.extend(self.skill_router.get_usage_summaries())
        
        total_time = time.time() - start_time
        self._emit("done", f"Pipeline complete in {total_time:.1f}s", output_files=output_files)
        
        return RunResult(
            success=best_candidate is not None and best_candidate.success,
            run_id=run_id,
            total_cad_iterations=cad_iteration,
            total_cam_iterations=cam_iteration,
            total_time_seconds=total_time,
            design_brief=brief,
            best_candidate=best_candidate,
            evaluation_report=final_report,
            output_files=output_files,
            gcode=gcode_content,
            usage_summary=usage,
            visual_payload_base64=best_visual_payload,
            toolpath_strategy=toolpath_strategy_output.model_dump() if toolpath_strategy_output else None,
            toolpath_strategy_file=toolpath_strategy_file,
        )

    def _resolve_machine_constraints(self, machine_constraints: Optional[dict[str, Any]]) -> MachineConstraints:
        """Resolve machine constraints from explicit input or machine setup defaults."""
        if machine_constraints:
            return MachineConstraints(**machine_constraints)

        machine = self.machine_setup.machine
        tools = getattr(self.machine_setup.tool_library, "tools", [])
        tool_ids = [f"T{tool.number}" for tool in tools]

        return MachineConstraints(
            max_rpm=machine.max_rpm,
            table_x_mm=machine.travel_x,
            table_y_mm=machine.travel_y,
            z_clearance_mm=machine.travel_z,
            tool_library=tool_ids,
        )

    @staticmethod
    def _build_flow_geometry_input(geometry_stats: GeometryStats) -> GeometryParametersOutput:
        """Build minimal GeometryParametersOutput from extracted geometry stats."""
        return GeometryParametersOutput(
            bounding_box_mm={
                "length_mm": geometry_stats.bounding_box_x,
                "width_mm": geometry_stats.bounding_box_y,
                "height_mm": geometry_stats.bounding_box_z,
            },
            reference_frame={"origin": "unknown", "primary_axis": "z"},
            features=[],
            critical_dimensions={
                "bounding_box_x_mm": geometry_stats.bounding_box_x,
                "bounding_box_y_mm": geometry_stats.bounding_box_y,
                "bounding_box_z_mm": geometry_stats.bounding_box_z,
            },
            material_notes="Derived from executed CAD geometry stats",
            confidence=0.6,
        )
    
    def _run_cam_loop(
        self,
        brief: DesignBrief,
        geometry_stats: GeometryStats,
        output_dir: Path,
        features: Optional[ExtractedFeatures] = None,
    ) -> tuple[str, int]:
        """Run the CAM closed-loop: plan → generate → evaluate → improve.
        
        Returns:
            Tuple of (final G-code string, number of CAM iterations)
        """
        cam_improvement: Optional[CAMImprovementPlan] = None
        
        for cam_iter in range(1, self.settings.max_cam_iterations + 1):
            
            # ── CAM PLAN ────────────────────────────────────────────────
            self._rate_limit_pause()
            self._emit(
                "cam",
                f"CAM iteration {cam_iter}: Planning machining strategy...",
                iteration=cam_iter,
            )
            
            strategy = self.cam_planner.plan_machining(
                brief, geometry_stats, cam_improvement
            )
            
            (output_dir / f"cam_iter{cam_iter}_strategy.json").write_text(
                strategy.model_dump_json(indent=2), encoding="utf-8"
            )
            
            self._emit(
                "cam",
                f"Strategy: {len(strategy.operations)} operations, {strategy.total_tools} tools",
                iteration=cam_iter,
            )
            
            # ── CAM GENERATE ────────────────────────────────────────────
            self._emit(
                "cam",
                f"Generating G-code...",
                iteration=cam_iter,
            )
            
            gcode = self.cam_generator.generate_gcode(
                strategy, geometry_stats,
                part_name=brief.part_name,
                improvement_plan=cam_improvement,
            )
            
            # ── G-CODE SIMULATION (Self-Test) ──────────────────────────
            m = self.machine_setup.machine
            self._emit("simulation", f"Simulating toolpath against {m.name}...", iteration=cam_iter)
            
            sim_result = simulate_gcode(
                gcode,
                stock_z_top=0.0,
                stock_z_bottom=-geometry_stats.bounding_box_z,
                machine_x=m.travel_x,
                machine_y=m.travel_y,
                machine_z=m.travel_z,
                max_rpm=m.max_rpm,
                max_feed=m.max_feed,
            )
            
            (output_dir / f"cam_iter{cam_iter}_simulation.json").write_text(
                sim_result.model_dump_json(indent=2), encoding="utf-8"
            )
            
            self._emit(
                "simulation",
                f"Simulation: {sim_result.summary()}",
                iteration=cam_iter,
                simulation={
                    "success": sim_result.success,
                    "time_seconds": sim_result.estimated_time_seconds,
                    "issues": len(sim_result.issues),
                },
            )
            
            # ── CAM EVALUATE ────────────────────────────────────────────
            self._rate_limit_pause()
            self._emit(
                "cam",
                f"Validating G-code ({len(gcode.split(chr(10)))} lines)...",
                iteration=cam_iter,
            )
            
            cam_report = self.cam_evaluator.evaluate(
                gcode, strategy, brief, geometry_stats, cam_iter
            )
            
            (output_dir / f"cam_iter{cam_iter}_evaluation.json").write_text(
                cam_report.model_dump_json(indent=2), encoding="utf-8"
            )
            
            self._emit(
                "cam",
                f"G-code valid: {cam_report.is_valid}, "
                f"quality: {cam_report.overall_quality}/10, "
                f"issues: {len(cam_report.issues)}",
                iteration=cam_iter,
            )
            
            # ── CHECK ───────────────────────────────────────────────────
            if cam_report.is_valid and cam_report.overall_quality >= 6:
                self._emit(
                    "cam",
                    f"G-code validated at CAM iteration {cam_iter}!",
                    iteration=cam_iter,
                )
                save_gcode(gcode, output_dir / "toolpath.nc")
                return gcode, cam_iter
            
            # ── CAM IMPROVE ─────────────────────────────────────────────
            if cam_iter < self.settings.max_cam_iterations:
                self._emit(
                    "cam",
                    f"Creating CAM improvement plan...",
                    iteration=cam_iter,
                )
                
                cam_improvement = self.cam_evaluator.create_improvement_plan(
                    cam_report, cam_iter
                )
                
                (output_dir / f"cam_iter{cam_iter}_improvement.json").write_text(
                    cam_improvement.model_dump_json(indent=2), encoding="utf-8"
                )
                
                self._emit(
                    "cam",
                    f"CAM improvement: {len(cam_improvement.critical_fixes)} fixes, "
                    f"{len(cam_improvement.parameter_changes)} param changes",
                    iteration=cam_iter,
                )
        
        # If we exhausted CAM iterations, save the last G-code anyway
        save_gcode(gcode, output_dir / "toolpath.nc")
        return gcode, cam_iter
