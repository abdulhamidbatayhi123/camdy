"""Camdy v2 — CAMBuilder.

Build subagent that consumes the plan's ``CAMStrategy``, calls registered CAM
skills, and produces a list of toolpath segments + G-code stub. Replaces the
LLM-driven generator portion of:
    - cam_planner.py
    - cam_generator.py

CAM operations are inherently safety-critical, so this builder is fully
deterministic — it composes deterministic skill outputs with a deterministic
post-processor (src/cam/gcode.py if present, otherwise a minimal local
fallback). LLMs are NOT in this code path.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from src.models.design_plan import CAMStep, CAMStrategy, DesignPlan
from src.skills import SKILL_REGISTRY


logger = logging.getLogger(__name__)


class CAMBuilder:
    """Expands plan CAM steps into toolpath segments and G-code."""

    def __init__(self, candidate_id: str = "cam_cand_01") -> None:
        self.candidate_id = candidate_id

    def build(self, plan: DesignPlan) -> "CAMBuildResult":
        if plan.cam_strategy is None or not plan.cam_strategy.steps:
            return CAMBuildResult(
                candidate_id=self.candidate_id,
                segments_per_step=[],
                gcode="",
                success=False,
                error="Plan has no CAM strategy.",
                summary={},
            )

        strategy = plan.cam_strategy
        segments_per_step: list[dict[str, Any]] = []
        warnings: list[str] = []
        total_seconds = 0.0

        for step in strategy.steps:
            if not step.enabled:
                continue
            try:
                step_result = self._run_step(plan, step)
            except Exception as exc:
                return CAMBuildResult(
                    candidate_id=self.candidate_id,
                    segments_per_step=segments_per_step,
                    gcode="",
                    success=False,
                    error=f"CAM skill {step.skill_key} failed: {exc}",
                    summary={},
                )
            segments_per_step.append({
                "step_id": step.step_id,
                "title": step.title,
                "skill_key": step.skill_key,
                "segments": [s.model_dump() for s in step_result.segments],
                "estimated_seconds": step_result.estimated_seconds,
                "warnings": step_result.warnings,
            })
            warnings.extend(step_result.warnings)
            total_seconds += step_result.estimated_seconds

        gcode = self._compose_gcode(strategy, segments_per_step)

        return CAMBuildResult(
            candidate_id=self.candidate_id,
            segments_per_step=segments_per_step,
            gcode=gcode,
            success=True,
            error=None,
            summary={
                "estimated_minutes": total_seconds / 60.0,
                "post_processor": strategy.post_processor,
                "warnings": warnings,
                "step_count": len(segments_per_step),
            },
        )

    # ------------------------------------------------------------------

    def _run_step(self, plan: DesignPlan, step: CAMStep) -> Any:
        if step.skill_key not in SKILL_REGISTRY:
            raise KeyError(f"Unknown CAM skill: {step.skill_key}")
        entry = SKILL_REGISTRY[step.skill_key]
        if entry.category != "cam":
            raise ValueError(f"Skill {step.skill_key} is not a CAM skill")

        # Resolve common inputs from plan + step. For facing we expect:
        # stock_length_mm, stock_width_mm, stock_top_z_mm, target_z_mm, ...
        stock = plan.cam_strategy.stock_dimensions_mm if plan.cam_strategy else None
        params: dict[str, Any] = dict(step.params)
        if stock and "stock_length_mm" not in params:
            params["stock_length_mm"] = stock[0]
        if stock and "stock_width_mm" not in params:
            params["stock_width_mm"] = stock[1]
        if stock and "stock_top_z_mm" not in params:
            params["stock_top_z_mm"] = stock[2]
        if "target_z_mm" not in params and stock:
            params["target_z_mm"] = stock[2] - 0.5  # face 0.5mm by default
        if "tool_diameter_mm" not in params:
            # Map tool_key like 'em_flat_6mm_2fl' → 6.0
            params["tool_diameter_mm"] = _diameter_from_tool_key(step.tool_key)

        input_obj = entry.input_model(**params)
        return entry.run(input_obj)

    def _compose_gcode(
        self,
        strategy: CAMStrategy,
        segments_per_step: list[dict[str, Any]],
    ) -> str:
        """Minimal G-code composer.

        Real post-processing (Mach3 / LinuxCNC / Bambu / Marlin specifics)
        belongs in src/cam/gcode.py — this is the v2 stub used until that
        module is rewired.
        """
        lines: list[str] = [
            f"; Camdy v2 — CAM output (post={strategy.post_processor})",
            "G21 ; mm",
            "G90 ; absolute",
            "G17 ; XY plane",
        ]
        for step_block in segments_per_step:
            lines.append(f"; --- {step_block['title']} ---")
            for seg in step_block["segments"]:
                code = {"rapid": "G0", "feed": "G1", "plunge": "G1"}.get(seg["move"], "G1")
                lines.append(f"{code} X{seg['x']:.3f} Y{seg['y']:.3f} Z{seg['z']:.3f}")
        lines.append("M30 ; end of program")
        return "\n".join(lines)


class CAMBuildResult:
    __slots__ = (
        "candidate_id", "segments_per_step", "gcode",
        "success", "error", "summary",
    )

    def __init__(
        self,
        candidate_id: str,
        segments_per_step: list[dict[str, Any]],
        gcode: str,
        success: bool,
        error: Optional[str],
        summary: dict[str, Any],
    ) -> None:
        self.candidate_id = candidate_id
        self.segments_per_step = segments_per_step
        self.gcode = gcode
        self.success = success
        self.error = error
        self.summary = summary


def _diameter_from_tool_key(tool_key: str) -> float:
    """Parse '6mm' out of 'em_flat_6mm_2fl' style keys. Falls back to 6.0."""
    import re
    m = re.search(r"(\d+(?:\.\d+)?)\s*mm", tool_key)
    return float(m.group(1)) if m else 6.0
