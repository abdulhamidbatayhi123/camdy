"""Camdy v2 — VerifierAgent.

Stage 3 of the v2 pipeline. Single verification surface that replaces three
older modules:
    - evaluator.py  (CAD candidate ranking)
    - cam_evaluator.py (CAM safety + collision check)
    - inspector.py (visual + dimension cross-check)

The Verifier produces a ``VerificationReport`` describing whether the
candidate passes manufacturing-readiness criteria. On failure it returns
specific issues PlanAgent / Iterator can act on.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Optional

from src.agents.base import BaseAgent
from src.models.design_plan import DesignPlan
from src.models.flow_skill import DesignBriefStrict


logger = logging.getLogger(__name__)


VERIFIER_SYSTEM_PROMPT = """You are the Camdy VerifierAgent.

You receive:
  - The locked DesignPlan
  - The candidate's geometry summary (bbox, mass, op count, validation flags)
  - Optional CAM toolpath summary
  - Optional rendered preview

You output a VerificationReport: passed (bool), issues (list[str]),
score (0..1), visual_score (0..1).

Hard rules:
1. Fail any candidate whose bbox exceeds DesignPlan.dimensions envelope.
2. Fail any candidate whose minimum wall thickness violates the spec.
3. For CNC processes, fail any toolpath with a recorded collision flag.
4. Score 1.0 means production-ready; 0.7+ means acceptable with notes;
   below 0.5 means re-iterate.
"""


@dataclass
class VerificationIssue:
    """A single verification issue."""
    code: str
    message: str
    severity: str = "error"  # 'error' | 'warning' | 'info'


@dataclass
class VerificationReport:
    """What the Verifier returns."""
    passed: bool
    score: float
    visual_score: Optional[float] = None
    issues: list[VerificationIssue] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_event_payload(self) -> dict[str, Any]:
        """Compact payload for VerificationEvent."""
        return {
            "passed": self.passed,
            "score": self.score,
            "visual_score": self.visual_score,
            "issues": [
                {"code": i.code, "message": i.message, "severity": i.severity}
                for i in self.issues
            ],
        }


class VerifierAgent(BaseAgent):
    """Single verification surface for CAD + CAM + visual."""

    def __init__(self) -> None:
        super().__init__(
            name="VerifierAgent",
            system_prompt=VERIFIER_SYSTEM_PROMPT,
            use_pro_model=False,  # Flash is fine for rubric-style evaluation
        )

    def verify(
        self,
        plan: DesignPlan,
        candidate_metrics: dict[str, Any],
        cam_summary: Optional[dict[str, Any]] = None,
    ) -> VerificationReport:
        """Run deterministic checks. LLM visual rating is optional and async.

        ``candidate_metrics`` is expected to contain at least:
            - bbox_mm: [L, W, H]
            - mass_g_estimate: float
            - min_wall_mm: float | None
            - validation_passed: bool
            - manifold: bool
        """
        issues: list[VerificationIssue] = []

        bbox = candidate_metrics.get("bbox_mm")
        if bbox and len(bbox) == 3:
            envelope = [
                plan.dimensions.max_length_mm,
                plan.dimensions.max_width_mm,
                plan.dimensions.max_height_mm,
            ]
            for axis_name, b, e in zip("LWH", bbox, envelope):
                if b > e + 0.5:  # 0.5mm tolerance for tessellation
                    issues.append(VerificationIssue(
                        code="bbox_exceeded",
                        message=f"{axis_name} dimension {b:.2f}mm exceeds envelope {e:.2f}mm",
                    ))

        min_wall = candidate_metrics.get("min_wall_mm")
        spec_min_wall = plan.dimensions.min_wall_thickness_mm
        if min_wall is not None and spec_min_wall is not None:
            if min_wall < spec_min_wall - 0.05:
                issues.append(VerificationIssue(
                    code="thin_wall",
                    message=(
                        f"Minimum wall {min_wall:.2f}mm is below spec "
                        f"{spec_min_wall:.2f}mm"
                    ),
                ))

        if not candidate_metrics.get("manifold", True):
            issues.append(VerificationIssue(
                code="non_manifold",
                message="Mesh is non-manifold; cannot 3D print or CAM safely.",
            ))

        if not candidate_metrics.get("validation_passed", True):
            issues.append(VerificationIssue(
                code="cadquery_validation",
                message="CadQuery script validation failed.",
            ))

        if cam_summary and cam_summary.get("collision", False):
            issues.append(VerificationIssue(
                code="cam_collision",
                message="CAM simulation reported a collision against fixture or stock.",
            ))

        # Score = fraction of checks passed (with severity weighting)
        weight = {"error": 0.25, "warning": 0.05, "info": 0.0}
        deduction = sum(weight.get(i.severity, 0.25) for i in issues)
        score = max(0.0, 1.0 - deduction)
        passed = all(i.severity != "error" for i in issues)

        return VerificationReport(
            passed=passed,
            score=score,
            visual_score=candidate_metrics.get("visual_score"),
            issues=issues,
            notes=[],
        )
