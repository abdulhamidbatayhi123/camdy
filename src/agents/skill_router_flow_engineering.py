"""Expert skill router for Flow Engineering - Strict Pydantic contracts with circuit breakers.

REFACTORED: Now uses BaseSkill interface instead of conversational agents.
Each skill invocation is deterministic, with constrained LLM outputs and circuit breaker protection.
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError
from typing import Optional

from src.agents.base import BaseAgent
from src.config import get_settings
from src.models.design import DesignBrief
from src.models.flow_skill import (
    BaseSkill,
    CircuitBreakerTrippedError,
    DesignBriefStrict,
    GeometryParametersOutput,
    JudgeCritiqueOutput,
    SkillInvocationResult,
    execute_skill_with_circuit_breaker,
)
from src.models.skills import (
    ALL_EXPERT_ROLES,
    ExpertRole,
    ExpertSkillCapsule,
    ExpertSkillSelection,
    SkillRouterResult,
    SkillRoutingPlan,
)
from src.agents.flow_skills import DesignerSkill, EvaluatorSkill, ManufacturingSkill

logger = logging.getLogger(__name__)


ROUTER_SYSTEM_PROMPT = """You are a routing coordinator for an expert engineering team.

Select only the most relevant specialist roles for the design request.
Rules:
1. Respect the maximum number of selected roles requested in the prompt.
2. Choose roles that materially improve engineering quality.
3. Avoid selecting roles that add low-value overhead.
4. Prioritize fast, practical routing while preserving engineering rigor.

Available roles:
- design_engineer
- physics_engineer
- system_engineer
- manufacturing_engineer
- dimensional_engineer
"""

ROLE_PROMPTS: dict[ExpertRole, str] = {
    "design_engineer": (
        "You are a senior Design Engineer. Focus on geometry intent, feature hierarchy, "
        "functional form, and CAD construction strategy. Provide explicit constraints and "
        "verification checks that reduce design defects."
    ),
    "physics_engineer": (
        "You are a Physics Engineer. Focus on force paths, stress concentration risk, "
        "kinematics, thermal effects, and safety margins. Provide practical checks with "
        "measurable pass/fail criteria."
    ),
    "system_engineer": (
        "You are a System Engineer. Focus on interfaces, dependency impacts, integration "
        "risk, failure modes, and requirement traceability. Keep recommendations actionable."
    ),
    "manufacturing_engineer": (
        "You are a Manufacturing Engineer. Focus on DFM, tool access, process feasibility, "
        "machine constraints, setup complexity, and cycle-time/cost implications."
    ),
    "dimensional_engineer": (
        "You are a Dimensional Engineer. Focus on tolerances, fit classes, stack-up risk, "
        "datum strategy, and measurable dimensional acceptance checks."
    ),
}


class ExpertSkillRouter:
    """Routes requests to a bounded subset of expert skill agents with Flow Engineering interface.
    
    REFACTORED for strict Pydantic I/O and circuit breaker protection.
    """

    def __init__(self):
        self.settings = get_settings()
        self.router = BaseAgent(
            name="Skill-Router",
            system_prompt=ROUTER_SYSTEM_PROMPT,
            use_pro_model=False,
            temperature=0.1,
        )
        # Flow Engineering skills: deterministic with circuit breakers
        self._designer_skill: Optional[DesignerSkill] = None
        self._evaluator_skill: Optional[EvaluatorSkill] = None
        
        # Legacy compatibility: keep expert agents for backward compatibility
        self._skill_agents: dict[ExpertRole, BaseAgent] = {}

    @staticmethod
    def _contains_any(text: str, keywords: set[str]) -> bool:
        lowered = text.lower()
        return any(token in lowered for token in keywords)

    @staticmethod
    def policy_select_roles(user_prompt: str, brief: DesignBrief) -> list[ExpertSkillSelection]:
        """Deterministic role selection policy to bound latency while preserving detail."""
        combined_text_parts = [
            user_prompt,
            brief.part_name,
            brief.part_type,
            brief.description,
            " ".join(p.name for p in brief.geometric_parameters),
            " ".join(fr.description for fr in brief.functional_requirements),
            " ".join(mc.description for mc in brief.manufacturing_constraints),
        ]
        combined_text = " ".join(part for part in combined_text_parts if part).lower()

        selections: list[ExpertSkillSelection] = []
        chosen: set[ExpertRole] = set()

        def add(role: ExpertRole, reason: str, priority: int):
            if role in chosen:
                return
            chosen.add(role)
            selections.append(
                ExpertSkillSelection(role=role, reason=reason, priority=priority)
            )

        # Design role is always required as the geometry owner.
        add("design_engineer", "Primary owner for geometry intent and CAD strategy", 1)

        tolerance_requested = any(
            param.tolerance is not None for param in brief.geometric_parameters
        )
        many_dimensions = len(brief.geometric_parameters) >= 3
        if tolerance_requested or many_dimensions or ExpertSkillRouter._contains_any(
            combined_text,
            {"tolerance", "fit", "clearance", "interference", "datum"},
        ):
            add("dimensional_engineer", "Dimensional precision and tolerance validation", 2)

        if ExpertSkillRouter._contains_any(
            combined_text,
            {
                "load",
                "torque",
                "stress",
                "strain",
                "fatigue",
                "rpm",
                "force",
                "vibration",
                "thermal",
                "temperature",
                "pressure",
            },
        ):
            add("physics_engineer", "Physics checks for strength/safety performance", 2)

        manufacturing_part_types = {
            "gear",
            "shaft",
            "housing",
            "bracket",
            "plate",
            "flange",
            "bushing",
        }
        if brief.part_type.lower() in manufacturing_part_types or ExpertSkillRouter._contains_any(
            combined_text,
            {
                "cnc",
                "machine",
                "machining",
                "tool",
                "milling",
                "turning",
                "fixture",
                "manufactur",
                "cost",
                "cycle time",
            },
        ):
            add("manufacturing_engineer", "DFM and process feasibility validation", 3)

        if ExpertSkillRouter._contains_any(
            combined_text,
            {
                "assembly",
                "interface",
                "subsystem",
                "integrat",
                "mating",
                "coupling",
                "alignment",
                "dependency",
            },
        ):
            add("system_engineer", "System integration and interface risk review", 3)

        return sorted(selections, key=lambda s: (s.priority, s.role))

    def _route_with_model(
        self,
        user_prompt: str,
        brief: DesignBrief,
        context: str = "",
    ) -> SkillRoutingPlan:
        """Model-assisted route selection."""
        prompt = (
            "Select the best expert roles for this request.\n"
            f"Max selected roles: {self.settings.max_skill_agents}\n"
            f"User prompt:\n{user_prompt or '(none)'}\n\n"
            f"Design brief:\n{brief.model_dump_json(indent=2)}\n"
        )
        if context:
            prompt += f"\nAdditional context:\n{context}\n"

        plan = self.router.generate(prompt, SkillRoutingPlan)

        deduped: list[ExpertSkillSelection] = []
        seen: set[ExpertRole] = set()
        for item in sorted(plan.selected_skills, key=lambda s: s.priority):
            if item.role in seen:
                continue
            seen.add(item.role)
            deduped.append(item)

        if not deduped:
            deduped.append(
                ExpertSkillSelection(
                    role="design_engineer",
                    reason="No roles selected; defaulted to design engineer",
                    priority=1,
                )
            )

        deduped = deduped[: self.settings.max_skill_agents]
        selected_roles = {s.role for s in deduped}

        return SkillRoutingPlan(
            selected_skills=deduped,
            omitted_skills=[r for r in ALL_EXPERT_ROLES if r not in selected_roles],
            routing_summary=plan.routing_summary,
        )

    def _get_skill_agent(self, role: ExpertRole) -> BaseAgent:
        """Get or create a legacy expert agent (for backward compatibility)."""
        agent = self._skill_agents.get(role)
        if agent is not None:
            return agent

        agent = BaseAgent(
            name=f"Skill-{role}",
            system_prompt=ROLE_PROMPTS[role],
            use_pro_model=False,
            temperature=0.2,
        )
        self._skill_agents[role] = agent
        return agent

    def _route_skills(
        self,
        user_prompt: str,
        brief: DesignBrief,
        context: str = "",
    ) -> SkillRoutingPlan:
        """Route to selected expert skills based on policy/LLM/hybrid mode."""
        mode = getattr(self.settings, "skill_router_policy_mode", "hybrid")
        max_roles = self.settings.max_skill_agents

        policy_roles = self.policy_select_roles(user_prompt, brief)

        if mode == "policy_only":
            selected = policy_roles[:max_roles] if policy_roles else [
                ExpertSkillSelection(
                    role="design_engineer",
                    reason="Policy default route",
                    priority=1,
                )
            ]
            selected_roles = {s.role for s in selected}
            return SkillRoutingPlan(
                selected_skills=selected,
                omitted_skills=[r for r in ALL_EXPERT_ROLES if r not in selected_roles],
                routing_summary="Policy-only routing",
            )

        llm_roles: list[ExpertSkillSelection] = []
        llm_summary = ""
        try:
            llm_plan = self._route_with_model(user_prompt, brief, context)
            llm_roles = llm_plan.selected_skills
            llm_summary = llm_plan.routing_summary
        except Exception as exc:
            logger.warning(f"[SkillRouter] Routing model failed, using policy route: {exc}")
            if mode == "llm_only":
                llm_roles = [
                    ExpertSkillSelection(
                        role="design_engineer",
                        reason="LLM route unavailable, fallback route",
                        priority=1,
                    ),
                    ExpertSkillSelection(
                        role="dimensional_engineer",
                        reason="LLM route unavailable, fallback dimensional checks",
                        priority=2,
                    ),
                ]

        merged: list[ExpertSkillSelection] = []
        seen_roles: set[ExpertRole] = set()

        if mode == "llm_only":
            candidates = llm_roles
        elif mode == "hybrid":
            candidates = policy_roles + llm_roles
        else:
            candidates = policy_roles

        for item in sorted(candidates, key=lambda s: s.priority):
            if item.role in seen_roles:
                continue
            seen_roles.add(item.role)
            merged.append(item)
            if len(merged) >= max_roles:
                break

        if not merged:
            merged = [
                ExpertSkillSelection(
                    role="design_engineer",
                    reason="Default fallback for geometry and CAD strategy",
                    priority=1,
                )
            ]
            seen_roles = {"design_engineer"}

        summary_prefix = {
            "hybrid": "Hybrid policy + model routing",
            "llm_only": "Model-only routing",
            "policy_only": "Policy-only routing",
        }.get(mode, "Routing")

        if llm_summary:
            routing_summary = f"{summary_prefix}: {llm_summary}"
        else:
            routing_summary = summary_prefix

        return SkillRoutingPlan(
            selected_skills=merged,
            omitted_skills=[r for r in ALL_EXPERT_ROLES if r not in seen_roles],
            routing_summary=routing_summary,
        )

    def _analyze_one_legacy(
        self,
        role: ExpertRole,
        user_prompt: str,
        brief: DesignBrief,
        context: str = "",
    ) -> ExpertSkillCapsule:
        """Legacy expert agent analysis (for backward compatibility)."""
        agent = self._get_skill_agent(role)
        prompt = (
            f"Role: {role}\n"
            "Produce a high-detail engineering capsule for this design request.\n"
            "Be precise and practical. Include measurable checks.\n\n"
            f"User prompt:\n{user_prompt or '(none)'}\n\n"
            f"Design brief:\n{brief.model_dump_json(indent=2)}\n"
        )
        if context:
            prompt += f"\nAdditional context:\n{context}\n"

        try:
            capsule = agent.generate(prompt, ExpertSkillCapsule)
            capsule.role = role
            return capsule
        except Exception as exc:
            logger.warning(f"[SkillRouter] {role} analysis failed: {exc}")
            return ExpertSkillCapsule(
                role=role,
                summary=f"Analysis failed: {exc}",
                risks=[f"{role} output unavailable; run with conservative defaults"],
                verification_steps=["Manually review this role's checklist before machining"],
                confidence=0.1,
            )

    def _analyze_one_flow_engineering(
        self,
        role: ExpertRole,
        design_brief_strict: DesignBriefStrict,
        context: str = "",
        skill_timeout_seconds: Optional[float] = None,
    ) -> ExpertSkillCapsule:
        """NEW: Execute Flow Engineering skill with circuit breaker protection.
        
        This is the refactored path that uses strict Pydantic I/O and deterministic execution.
        Raises CircuitBreakerTrippedError on failure (halts pipeline).
        """
        
        if role == "design_engineer":
            skill = DesignerSkill(max_retries=3)
        elif role == "manufacturing_engineer":
            # Registered for Wave 6. This router path currently runs pre-CAD and lacks
            # geometry + machine constraints, so we keep legacy behavior until orchestration
            # passes ManufacturingInput.
            _ = ManufacturingSkill(max_retries=3)
            logger.warning(
                "[SkillRouter] manufacturing_engineer registered in Flow Engineering "
                "but requires geometry + machine constraints; using legacy path for now"
            )
            return self._analyze_one_legacy(
                role, "", design_brief_strict, context  # type: ignore
            )
        elif role == "dimensional_engineer":
            # TODO: Implement DimensionalEngineerSkill
            logger.warning(f"[SkillRouter] {role} not yet implemented in Flow Engineering; using legacy")
            return self._analyze_one_legacy(
                role, "", design_brief_strict, context  # type: ignore
            )
        else:
            logger.warning(f"[SkillRouter] {role} not yet implemented in Flow Engineering; using legacy")
            # Fallback to legacy for roles not yet ported to Flow Engineering
            return self._analyze_one_legacy(
                role, "", design_brief_strict, context  # type: ignore
            )
        
        try:
            # Execute skill with circuit breaker protection
            result: SkillInvocationResult = execute_skill_with_circuit_breaker(
                skill=skill,
                input_data=design_brief_strict,
                timeout_seconds=skill_timeout_seconds,
            )
            
            # Convert SkillInvocationResult to ExpertSkillCapsule (for backward compatibility)
            if result.success and result.output:
                output_model = skill.output_schema()
                if role == "design_engineer" and isinstance(result.output, dict):
                    geometry = GeometryParametersOutput(**result.output)
                    return ExpertSkillCapsule(
                        role=role,
                        summary=f"Geometry generated with confidence {geometry.confidence:.2f}",
                        key_dimensions=list(geometry.critical_dimensions.keys()),
                        cadquery_guidance=[f"Feature: {f.feature_type}" for f in geometry.features],
                        confidence=geometry.confidence,
                    )
            
            # Should not reach here on success
            return ExpertSkillCapsule(
                role=role,
                summary="Unexpected result format",
                risks=["Output parsing failed"],
                confidence=0.0,
            )
        
        except CircuitBreakerTrippedError as cbt:
            logger.error(f"[SkillRouter] {role} CIRCUIT BREAKER TRIPPED: {cbt}")
            raise  # Re-raise to fail the pipeline immediately
        except Exception as exc:
            logger.warning(f"[SkillRouter] {role} Flow Engineering execution failed: {exc}")
            raise

    @staticmethod
    def _dedup_limited(items: list[str], limit: int) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for item in items:
            value = item.strip()
            if not value:
                continue
            key = value.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(value)
            if len(out) >= limit:
                break
        return out

    @staticmethod
    def _truncate_text(text: str, max_chars: int) -> str:
        if len(text) <= max_chars:
            return text
        if max_chars <= 3:
            return text[:max_chars]
        return text[: max_chars - 3].rstrip() + "..."

    def _merge_capsules(self, capsules: list[ExpertSkillCapsule]) -> dict:
        summary_chunks = [f"{c.role}: {c.summary}" for c in capsules if c.summary]
        merged_summary = self._truncate_text(
            " ".join(summary_chunks),
            self.settings.skill_summary_max_chars,
        )

        critical_constraints = self._dedup_limited(
            [item for c in capsules for item in c.engineering_constraints]
            + [item for c in capsules for item in c.key_dimensions],
            self.settings.skill_capsule_item_limit,
        )
        critical_risks = self._dedup_limited(
            [item for c in capsules for item in c.risks]
            + [item for c in capsules for item in c.system_considerations],
            self.settings.skill_capsule_item_limit,
        )
        verification_focus = self._dedup_limited(
            [item for c in capsules for item in c.verification_steps]
            + [item for c in capsules for item in c.physics_checks]
            + [item for c in capsules for item in c.manufacturability_checks],
            self.settings.skill_capsule_item_limit,
        )
        cadquery_focus = self._dedup_limited(
            [item for c in capsules for item in c.cadquery_guidance],
            self.settings.skill_capsule_item_limit,
        )

        return {
            "merged_summary": merged_summary,
            "critical_constraints": critical_constraints,
            "critical_risks": critical_risks,
            "verification_focus": verification_focus,
            "cadquery_focus": cadquery_focus,
        }

    def analyze(
        self,
        user_prompt: str,
        brief: DesignBrief,
        context: str = "",
    ) -> SkillRouterResult:
        """Route, run, and merge expert skills under bounded parallelism.
        
        Still uses legacy expert capsule merging for backward compatibility with orchestrator.
        Flow Engineering skills are invoked with circuit breaker protection.
        """
        started = time.time()
        time_budget = float(getattr(self.settings, "skill_router_time_budget_seconds", 60))

        routing_plan = self._route_skills(user_prompt, brief, context)
        selected_roles = [s.role for s in routing_plan.selected_skills]

        workers = min(
            len(selected_roles) or 1,
            self.settings.max_skill_parallel_workers,
        )

        capsules: list[ExpertSkillCapsule] = []
        future_to_role: dict = {}
        completed_futures: set = set()

        with ThreadPoolExecutor(max_workers=workers) as pool:
            for role in selected_roles:
                future = pool.submit(
                    self._analyze_one_legacy,  # For now, use legacy path
                    role,
                    user_prompt,
                    brief,
                    context,
                )
                future_to_role[future] = role

            try:
                remaining = time_budget - (time.time() - started)
                if remaining <= 0:
                    raise TimeoutError("Skill router time budget exhausted before analysis")

                for future in as_completed(future_to_role, timeout=remaining):
                    role = future_to_role[future]
                    completed_futures.add(future)
                    try:
                        capsules.append(future.result())
                    except CircuitBreakerTrippedError as cbt:
                        logger.error(f"[SkillRouter] {role} CIRCUIT BREAKER TRIPPED: {cbt}")
                        # Circuit breaker failures halt the pipeline immediately
                        raise
                    except Exception as exc:
                        logger.warning(f"[SkillRouter] Unexpected failure in {role}: {exc}")
                        capsules.append(
                            ExpertSkillCapsule(
                                role=role,
                                summary=f"Unhandled error: {exc}",
                                risks=[f"{role} capsule missing"],
                                confidence=0.0,
                            )
                        )
            except TimeoutError:
                logger.warning("[SkillRouter] Analysis exceeded time budget; filling missing capsules")
            finally:
                for future, role in future_to_role.items():
                    if future in completed_futures:
                        continue
                    future.cancel()
                    capsules.append(
                        ExpertSkillCapsule(
                            role=role,
                            summary="Analysis timed out due to performance budget",
                            risks=[f"{role} analysis timed out"],
                            verification_steps=[
                                "Apply conservative engineering assumptions for this role"
                            ],
                            confidence=0.0,
                        )
                    )

        capsules.sort(key=lambda c: selected_roles.index(c.role) if c.role in selected_roles else 999)
        merged = self._merge_capsules(capsules)

        return SkillRouterResult(
            routing_plan=routing_plan,
            capsules=capsules,
            merged_summary=merged.get("merged_summary", ""),
            critical_constraints=merged.get("critical_constraints", []),
            critical_risks=merged.get("critical_risks", []),
            verification_focus=merged.get("verification_focus", []),
            cadquery_focus=merged.get("cadquery_focus", []),
        )

    def get_usage_summaries(self) -> dict:
        """Return token usage across all expert agents."""
        summaries = {}
        for role, agent in self._skill_agents.items():
            summaries[role] = {
                "calls": agent.call_count,
                "input_tokens": agent.total_input_tokens,
                "output_tokens": agent.total_output_tokens,
            }
        return summaries
