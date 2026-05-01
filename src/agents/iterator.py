"""Camdy v2 — Iterator (was synthesizer.py).

Renamed for clarity. The Iterator is what turns a verifier failure into the
*next* iteration of the plan. It's the only component that re-issues plan
patches based on a verifier report.

Replaces: synthesizer.py.
"""

from __future__ import annotations

import logging
from typing import Optional

from src.agents.base import BaseAgent
from src.agents.verifier import VerificationReport
from src.models.design_plan import DesignPlan, PlanPatch, PlanPatchBatch


logger = logging.getLogger(__name__)


ITERATOR_SYSTEM_PROMPT = """You are the Camdy Iterator.

When verification fails, you decide what to change about the DesignPlan to
make the next iteration likely to pass. You output a list of PlanPatch
operations.

Hard rules:
1. Make minimal patches. Do not rewrite the plan.
2. Address ONLY the issues called out in the VerificationReport.
3. Patches should target chip-level fields (material, dimensions, tolerance,
   process, single op params). Do not invent op_ids.
4. If you cannot patch the issue (e.g. user-supplied geometry is bad),
   return zero patches and log a note in the explanation.
"""


class IteratorAgent(BaseAgent):
    """Patches a plan in response to a verification failure."""

    def __init__(self) -> None:
        super().__init__(
            name="IteratorAgent",
            system_prompt=ITERATOR_SYSTEM_PROMPT,
            use_pro_model=False,
        )

    def patch_for_failure(
        self,
        plan: DesignPlan,
        report: VerificationReport,
    ) -> Optional[PlanPatchBatch]:
        """Return a patch batch that addresses the verifier's issues.

        v2 fallback: deterministic remediation for known issue codes. The
        LLM upgrade path can replace this when richer reasoning is needed.
        """
        if report.passed:
            return None

        patches: list[PlanPatch] = []
        for issue in report.issues:
            if issue.code == "bbox_exceeded":
                # Bump envelope by 10% so the next candidate fits.
                patches.append(PlanPatch(
                    op="set",
                    path="dimensions.max_length_mm",
                    value=plan.dimensions.max_length_mm * 1.1,
                ))
                patches.append(PlanPatch(
                    op="set",
                    path="dimensions.max_width_mm",
                    value=plan.dimensions.max_width_mm * 1.1,
                ))
                patches.append(PlanPatch(
                    op="set",
                    path="dimensions.max_height_mm",
                    value=plan.dimensions.max_height_mm * 1.1,
                ))

            elif issue.code == "thin_wall":
                if plan.dimensions.min_wall_thickness_mm:
                    patches.append(PlanPatch(
                        op="set",
                        path="dimensions.min_wall_thickness_mm",
                        value=plan.dimensions.min_wall_thickness_mm * 1.2,
                    ))

            elif issue.code == "cam_collision":
                # Reduce stepover to be safer.
                if plan.cam_strategy and plan.cam_strategy.steps:
                    first_step = plan.cam_strategy.steps[0]
                    patches.append(PlanPatch(
                        op="set",
                        path=f"cam_strategy.steps[0].params.stepover_ratio",
                        value=0.4,
                    ))

        if not patches:
            return None

        return PlanPatchBatch(plan_id=plan.plan_id, patches=patches)
