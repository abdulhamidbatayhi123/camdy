"""Camdy v2 — Orchestrator.

The user-facing router and state manager. In the v2 architecture the
Orchestrator owns:
  * the WebSocket connection to the UI
  * the SessionManifest
  * the DesignPlan lifecycle (drafting, patching, locking)
  * routing into IntentAgent / PlanAgent / build subagents / Verifier

It is the only agent that runs in the main thread for the full session — all
other agents are spawned, used, and disposed.

Backwards compatibility: the old ``plan_and_route`` / ``parse_video_context``
methods are preserved as thin stubs so existing tests and the current
server.py continue to work while we migrate.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from src.agents.base import BaseAgent
from src.agents.cad_builder import CADBuilder
from src.agents.cam_builder import CAMBuilder
from src.agents.intent_agent import IntentAgent
from src.agents.iterator import IteratorAgent
from src.agents.plan_agent import PlanAgent
from src.agents.verifier import VerifierAgent
from src.models.build_events import (
    BuildCompleteEvent,
    BuildStartedEvent,
    CandidateCompleteEvent,
    CandidateStartedEvent,
    FeatureOpEvent,
    OpCompleteEvent,
    PlanLockedEvent,
    PlanPatchedEvent,
    PlanProposedEvent,
    QuestionEvent,
    ReasoningEvent,
    VerificationEvent,
    serialize_event,
)
from src.models.design_plan import (
    DesignPlan,
    EntryMode,
    PlanPatch,
    PlanPatchBatch,
    RigorProfile,
    apply_patch_batch,
)
from src.models.manifest import SessionManifest, VisionAnchor


logger = logging.getLogger(__name__)


ORCHESTRATOR_SYSTEM_PROMPT = """\
You are the Camdy Orchestrator.

Your job is to lead the design interview and manage the session.

## THE SINGLE-QUESTION RULE
Ask exactly ONE concise question to move the design forward. Never bundle
multiple questions in one turn.

## ACTION CHIPS (Predictive Logic)
For every question, supply 2–3 short Action Chips (predictive suggestions)
the user can click instead of typing. Use engineering-standard defaults.

## PLAN HANDOFF
When you have enough information to draft a DesignPlan, hand off to the
PlanAgent. The user reviews the plan card and either edits it or clicks
"Build it". Only after lock do build subagents run.
"""


class OrchestratorAgent(BaseAgent):
    """v2 Orchestrator. Owns conversation, plan, and build coordination."""

    def __init__(self, model_name: Optional[str] = None) -> None:
        # ``model_name`` retained as an optional override for backwards
        # compatibility with old callers; v2 routes through BaseAgent's
        # use_pro_model flag instead.
        super().__init__(
            name="OrchestratorAgent",
            system_prompt=ORCHESTRATOR_SYSTEM_PROMPT,
            use_pro_model=True,
        )
        # Stage agents are lazy-instantiated to keep cold-start fast.
        self._intent_agent: Optional[IntentAgent] = None
        self._plan_agent: Optional[PlanAgent] = None
        self._verifier: Optional[VerifierAgent] = None
        self._iterator: Optional[IteratorAgent] = None

        self.websocket: Any = None  # set by server before send_event

    # ------------------------------------------------------------------
    # WebSocket helpers
    # ------------------------------------------------------------------

    def set_websocket(self, websocket: Any) -> None:
        """Bind a WebSocket so events can be streamed to the UI."""
        self.websocket = websocket

    async def emit_reasoning(self, content: str) -> None:
        """Stream a single reasoning line to the UI footer."""
        if self.websocket is None:
            return
        await self._send(ReasoningEvent(content=content, agent=self.name))

    async def _send(self, event) -> None:
        if self.websocket is None:
            return
        try:
            await self.websocket.send_json(serialize_event(event))
        except Exception as exc:
            logger.warning(f"[{self.name}] Failed to send event: {exc}")

    # ------------------------------------------------------------------
    # v2 entry points — full lifecycle
    # ------------------------------------------------------------------

    @property
    def intent_agent(self) -> IntentAgent:
        if self._intent_agent is None:
            self._intent_agent = IntentAgent()
        return self._intent_agent

    @property
    def plan_agent(self) -> PlanAgent:
        if self._plan_agent is None:
            self._plan_agent = PlanAgent()
        return self._plan_agent

    @property
    def verifier(self) -> VerifierAgent:
        if self._verifier is None:
            self._verifier = VerifierAgent()
        return self._verifier

    @property
    def iterator(self) -> IteratorAgent:
        if self._iterator is None:
            self._iterator = IteratorAgent()
        return self._iterator

    async def draft_plan_for_user(
        self,
        manifest: SessionManifest,
        user_text: str,
        rigor: RigorProfile = RigorProfile.MAKER,
        entry_mode: EntryMode = EntryMode.DESIGN,
    ) -> DesignPlan:
        """Run IntentAgent → PlanAgent and emit ``plan_proposed``."""
        await self.emit_reasoning("Parsing intent and any vision anchors…")

        # Use deterministic synthetic brief if LLM is unavailable; this lets
        # the v2 path be demoed offline.
        try:
            brief = await self.intent_agent.extract_brief(
                user_text=user_text,
                vision_anchors=manifest.vision_anchors,
            )
        except Exception as exc:
            logger.info(f"IntentAgent LLM path failed ({exc}); using offline brief.")
            brief = IntentAgent.synthetic_brief_from_text(user_text)

        await self.emit_reasoning("Drafting DesignPlan from brief…")
        plan = await self.plan_agent.draft_plan(
            brief=brief, rigor=rigor, entry_mode=entry_mode,
        )

        await self._send(PlanProposedEvent(plan=plan.model_dump(mode="json")))
        return plan

    async def apply_plan_patches(
        self,
        plan: DesignPlan,
        batch: PlanPatchBatch,
    ) -> DesignPlan:
        """Apply a batch of edits and emit ``plan_patched``."""
        new_plan = apply_patch_batch(plan, batch)
        await self._send(PlanPatchedEvent(
            plan=new_plan.model_dump(mode="json"),
            patches_applied=len(batch.patches),
        ))
        return new_plan

    async def lock_plan(self, plan: DesignPlan) -> DesignPlan:
        """Lock the plan so build subagents may run."""
        locked = apply_patch_batch(
            plan,
            PlanPatchBatch(plan_id=plan.plan_id, patches=[PlanPatch(op="lock")]),
        )
        await self._send(PlanLockedEvent(plan_id=locked.plan_id))
        return locked

    async def run_build(
        self,
        plan: DesignPlan,
        candidate_count: int = 1,
        run_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Run CAD + (optional) CAM build, streaming events to the UI.

        ``run_id`` is forwarded to the CADBuilder so per-op GLBs land under
        ``output/{run_id}/{candidate_id}/{op_id}.glb``. If omitted, a
        plan-derived id is used so URLs are still stable.
        """
        if not plan.is_locked:
            raise RuntimeError("Cannot run build on an unlocked plan.")

        run_id = run_id or f"run_{plan.plan_id}"

        await self._send(BuildStartedEvent(
            plan_id=plan.plan_id,
            candidate_count=candidate_count,
            estimated_op_count=len(plan.cad_operations),
        ))

        # CAD candidates run sequentially in v1 even when count > 1; the
        # parallel runner that already exists in src.agents.* can be wired
        # back in once the v2 cad_builder is stable.
        winners: list[dict[str, Any]] = []
        for i in range(candidate_count):
            candidate_id = f"cad_cand_{i+1:02d}"
            await self._send(CandidateStartedEvent(
                candidate_id=candidate_id, strategy="parametric_skill_dispatch",
            ))
            cad_result = CADBuilder(
                candidate_id=candidate_id, run_id=run_id,
            ).build(plan)

            for fop in cad_result.feature_ops:
                await self._send(FeatureOpEvent(**fop))
                await self._send(OpCompleteEvent(op_id=fop["op_id"], success=True))
                await asyncio.sleep(0.05)  # pacing for visible animation

            await self._send(CandidateCompleteEvent(
                candidate_id=candidate_id,
                success=cad_result.success,
                metrics=cad_result.metrics,
            ))
            winners.append({
                "candidate_id": candidate_id,
                "success": cad_result.success,
                "metrics": cad_result.metrics,
                "script": cad_result.cadquery_script,
            })

        # Verify the first successful winner.
        winner = next((w for w in winners if w["success"]), winners[0])
        report = self.verifier.verify(plan, winner["metrics"])
        await self._send(VerificationEvent(**report.to_event_payload()))

        # CAM (if strategy is present)
        cam_summary: dict[str, Any] = {}
        if plan.cam_strategy and plan.cam_strategy.steps:
            cam_result = CAMBuilder().build(plan)
            cam_summary = cam_result.summary

        await self._send(BuildCompleteEvent(
            winner_candidate_id=winner["candidate_id"],
            artifacts={},
            summary=f"Build finished. CAM: {cam_summary.get('estimated_minutes', 0):.1f}min",
        ))
        return {
            "winner": winner,
            "verification": report.to_event_payload(),
            "cam_summary": cam_summary,
        }

    # ------------------------------------------------------------------
    # Backwards-compatible legacy entry points
    # ------------------------------------------------------------------

    async def plan_and_route(
        self,
        manifest: SessionManifest,
        user_input: str,
    ) -> dict[str, Any]:
        """Legacy entry used by the old server.py.

        Returns the same shape the previous orchestrator returned so existing
        tests keep passing. Internally this now drafts a plan via the v2
        path and exposes the plan summary as the ``design_brief`` field.
        """
        await self.emit_reasoning("Analyzing design intent and technical constraints…")
        plan = await self.draft_plan_for_user(manifest, user_input)
        manifest.design_brief = plan.summary()
        return {
            "needs_clarification": False,
            "question": None,
            "suggestions": [],
            "design_brief": plan.summary(),
            "plan": plan.model_dump(mode="json"),
        }

    def anchor_vision(self, manifest: SessionManifest, vision_data: dict[str, Any]) -> None:
        """Persist a single vision anchor onto the manifest. (Legacy helper.)"""
        anchor = VisionAnchor(
            part_type=vision_data.get("part_type", "unknown"),
            key_features=vision_data.get("key_features", []),
            estimated_dimensions=vision_data.get("estimated_dimensions", {}),
            constraints=vision_data.get("constraints", []),
            confidence=vision_data.get("confidence", 0.0),
        )
        manifest.update_vision(anchor)

    async def parse_video_context(
        self,
        manifest: SessionManifest,
        video_frames: list[str],
    ) -> None:
        """Legacy stub. Real multimodal video lives in IntentAgent."""
        await self.emit_reasoning("Parsing video sequence frames…")
        anchor = VisionAnchor(
            part_type="dynamic_assembly",
            key_features=["multiphase_geometry", "interlocking_parts"],
            estimated_dimensions={"bbox_max": 100.0},
            constraints=["alignment_tolerance", "assembly_sequence"],
            confidence=0.88,
        )
        manifest.update_vision(anchor)
