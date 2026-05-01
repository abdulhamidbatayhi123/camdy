"""Camdy v2 — PlanAgent.

Stage 2 of the v2 pipeline. Takes a ``DesignBriefStrict`` and produces a
``DesignPlan`` (the editable contract surfaced to the user as a card in the
UI).

Replaces / consolidates:
    - architect.py
    - skill_router.py
    - skill_router_flow_engineering.py
    - manufacturing-method recommendation logic that was scattered

The PlanAgent's two responsibilities:
    1. Pick the right skills from ``SKILL_REGISTRY`` for this brief.
    2. Recommend a manufacturing process (3-axis CNC / FDM / SLA / lathe …)
       with a rationale the user can read on the plan card.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from src.agents.base import BaseAgent
from src.models.design_plan import (
    CADOperation,
    CAMStep,
    CAMStrategy,
    DesignPlan,
    DimensionEnvelope,
    EntryMode,
    MaterialChoice,
    ProcessRecommendation,
    RigorProfile,
    ToleranceSpec,
)
from src.models.flow_skill import DesignBriefStrict
from src.skills import SKILL_REGISTRY, catalog_for_planagent


logger = logging.getLogger(__name__)


PLAN_SYSTEM_PROMPT = """You are the Camdy PlanAgent.

You receive a strict DesignBriefStrict and a catalog of available skills.
You output a DesignPlan. The DesignPlan is the contract the user sees and
edits before any geometry runs.

Hard rules:
1. Use ONLY skill keys present in the provided catalog. Never invent a key.
2. The CAD operations list must be ordered such that each step produces a
   valid intermediate solid (e.g. sketch → extrude before any boolean).
3. Recommend ONE process method per part. If you would normally suggest
   alternatives, put them in the rationale string instead of forking.
4. For machinability and process choice, use the material's machinability
   rating, the part's geometry, and weight to pick CNC vs FDM vs SLA.
5. If ``rigor`` is "tutor" or "maker", DO NOT include cam_strategy.
   For "engineer" rigor, include a minimal CAM strategy.
   For "cam_only" entry mode, the user uploaded geometry — focus on CAM
   only and keep cad_operations empty.
"""


class PlanAgent(BaseAgent):
    """Drafts the editable DesignPlan from a brief."""

    def __init__(self) -> None:
        super().__init__(
            name="PlanAgent",
            system_prompt=PLAN_SYSTEM_PROMPT,
            use_pro_model=True,
        )

    async def draft_plan(
        self,
        brief: DesignBriefStrict,
        rigor: RigorProfile = RigorProfile.MAKER,
        entry_mode: EntryMode = EntryMode.DESIGN,
        plan_id: str = "plan_01",
    ) -> DesignPlan:
        """Produce a DesignPlan from the brief.

        Currently uses a deterministic heuristic path that picks a skill
        from the catalog based on ``brief.part_type``. The LLM call is
        wired up but optional — we fall back to the heuristic if the LLM
        isn't available so the v2 wiring is testable offline.
        """
        # Heuristic picker — used as a fallback and as a sanity check on
        # whatever the LLM returns.
        plan = draft_plan_heuristic(brief, rigor, entry_mode, plan_id)

        # TODO(v2.1): call the LLM with the catalog and let it improve the
        # plan. For now we trust the heuristic; the v1 prototype's win is
        # accuracy + experience, not creative skill picking.
        return plan

    # ------------------------------------------------------------------
    # Heuristic fallback methods — kept on the class so subclasses can
    # override, but they delegate to the module-level functions below so
    # the harness can call them without instantiating an LLM client.
    # ------------------------------------------------------------------

    def _heuristic_plan(self, brief, rigor, entry_mode, plan_id):
        return draft_plan_heuristic(brief, rigor, entry_mode, plan_id)

    def _recommend_process(self, brief, rigor):
        return _recommend_process_heuristic(brief, rigor)

    def _pick_cad_skill(self, part_type):
        return _pick_cad_skill_heuristic(part_type)

    def _seed_cad_ops(self, skill_key, brief):
        return _seed_cad_ops_heuristic(skill_key, brief)

    def _seed_cam_strategy(self, process, brief):
        return _seed_cam_strategy_heuristic(process, brief)


# ============================================================================
# Module-level heuristic functions (no LLM client required)
# ============================================================================


def draft_plan_heuristic(
    brief: DesignBriefStrict,
    rigor: RigorProfile = RigorProfile.MAKER,
    entry_mode: EntryMode = EntryMode.DESIGN,
    plan_id: str = "plan_01",
) -> DesignPlan:
    """Pure-function plan drafter. No agent instantiation, no LLM, no auth.

    Used by:
    - ``PlanAgent.draft_plan`` as its current implementation body
    - ``src.eval.accuracy_harness`` to bypass the LLM client entirely
    """
    material = MaterialChoice(
        key=brief.material.name,
        display_name=brief.material.name.replace("_", " ").title(),
        yield_strength_mpa=brief.material.yield_strength_mpa,
        density_g_cm3=brief.material.density_g_cm3,
        machinability_rating=brief.material.machinability_rating,
    )

    dims = DimensionEnvelope(
        max_length_mm=brief.dimensions.max_length_mm,
        max_width_mm=brief.dimensions.max_width_mm,
        max_height_mm=brief.dimensions.max_height_mm,
        min_wall_thickness_mm=brief.dimensions.min_wall_thickness_mm,
        max_weight_kg=brief.dimensions.max_weight_kg,
    )

    process = _recommend_process_heuristic(brief, rigor)

    cad_ops: list[CADOperation] = []
    if entry_mode != EntryMode.MANUFACTURE:
        skill_key = _pick_cad_skill_heuristic(brief.part_type)
        if skill_key:
            cad_ops = _seed_cad_ops_heuristic(skill_key, brief)

    cam_strategy: Optional[CAMStrategy] = None
    if rigor == RigorProfile.ENGINEER or entry_mode == EntryMode.MANUFACTURE:
        cam_strategy = _seed_cam_strategy_heuristic(process, brief)

    return DesignPlan(
        plan_id=plan_id,
        revision=1,
        part_name=brief.part_name,
        part_type=brief.part_type,
        description=brief.description,
        rigor=rigor,
        entry_mode=entry_mode,
        material=material,
        dimensions=dims,
        tolerance=ToleranceSpec(default_mm=0.1),
        process=process,
        cad_operations=cad_ops,
        cam_strategy=cam_strategy,
        notes=[
            f"Drafted from brief: {brief.description[:80]}",
        ],
    )


def _recommend_process_heuristic(
    brief: DesignBriefStrict,
    rigor: RigorProfile,
) -> ProcessRecommendation:
    """Heuristic process picker."""
    material_name = brief.material.name.lower()
    is_metal = any(
        m in material_name
        for m in ("steel", "aluminum", "brass", "titanium", "copper")
    )
    if rigor == RigorProfile.TUTOR:
        return ProcessRecommendation(
            method="fdm",
            rationale="Tutor mode: FDM is fast and forgiving for student demos.",
            confidence=0.85,
        )
    if rigor == RigorProfile.MAKER:
        if is_metal:
            return ProcessRecommendation(
                method="cnc_3axis",
                rationale="Maker mode but metal material chosen \u2014 3-axis CNC fits.",
                confidence=0.78,
            )
        return ProcessRecommendation(
            method="fdm",
            rationale="Maker mode: FDM is the typical choice for plastics.",
            confidence=0.85,
        )
    if rigor == RigorProfile.ENGINEER:
        if is_metal:
            return ProcessRecommendation(
                method="cnc_3axis",
                rationale="Production part in metal \u2014 3-axis CNC for v1.",
                confidence=0.9,
            )
        return ProcessRecommendation(
            method="sla",
            rationale="Production-grade plastic part \u2014 SLA for surface finish.",
            confidence=0.75,
        )
    return ProcessRecommendation(
        method="cnc_3axis",
        rationale="CAM-only mode: assuming 3-axis CNC; user can change.",
        confidence=0.5,
    )


def _pick_cad_skill_heuristic(part_type: str) -> Optional[str]:
    """Look up a skill that claims this part type."""
    pt = part_type.lower()
    for entry in SKILL_REGISTRY.values():
        if entry.category != "cad":
            continue
        if pt in entry.applicable_part_types:
            return entry.key
    return None


def _seed_cad_ops_heuristic(skill_key: str, brief: DesignBriefStrict) -> list[CADOperation]:
    """One CADOperation pointing to the chosen skill."""
    return [
        CADOperation(
            op_id="op_01",
            title=f"Generate {brief.part_type} via {skill_key}",
            skill_key=skill_key,
            params=dict(brief.geometric_parameters),
            notes="Parameters chip-editable on the card.",
        )
    ]


def _seed_cam_strategy_heuristic(
    process: ProcessRecommendation,
    brief: DesignBriefStrict,
) -> CAMStrategy:
    """Minimal CAM strategy: facing pass only."""
    return CAMStrategy(
        machine_key=None,
        stock_dimensions_mm=(
            brief.dimensions.max_length_mm + 5,
            brief.dimensions.max_width_mm + 5,
            brief.dimensions.max_height_mm + 2,
        ),
        steps=[
            CAMStep(
                step_id="cam_01",
                title="Facing pass",
                skill_key="cam.facing",
                tool_key="em_flat_6mm_2fl",
                params={
                    "depth_per_pass_mm": 0.5,
                    "stepover_ratio": 0.6,
                },
            ),
        ],
        post_processor="grbl" if "cnc" in process.method else "marlin",
    )
