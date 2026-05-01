"""Camdy v2 — CADBuilder.

Build subagent that consumes a single ``CADOperation`` (or the full plan's
op list), calls the registered skills, and emits ordered ``FeatureOpEvent``
payloads to the WebSocket. Replaces:
    - generator.py
    - architect.py (the synthesis bits)
    - cam_generator.py wired the CAD half implicitly

The builder itself is *almost* deterministic — it only calls deterministic
skills. The LLM-based parameter exploration (e.g. trying 3 different gear
modules) belongs in PlanAgent / Iterator, not here. This keeps the Builder
fast, parallelizable, and cheap to scale.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Iterable, Optional

from src.models.design_plan import CADOperation, DesignPlan
from src.skills import SKILL_REGISTRY


logger = logging.getLogger(__name__)


# Default location where per-op GLBs are dropped. The server mounts this
# directory at /runs so the frontend can fetch GLBs by URL.
DEFAULT_RUN_OUTPUT_ROOT = Path("output")


class CADBuilder:
    """Expands plan ops into FeatureOp dicts, GLB files, and a CadQuery script."""

    def __init__(
        self,
        candidate_id: str = "cand_01",
        run_id: str = "run_local",
        output_root: Optional[Path] = None,
        emit_glb: bool = True,
    ) -> None:
        self.candidate_id = candidate_id
        self.run_id = run_id
        self.output_root = Path(output_root) if output_root else DEFAULT_RUN_OUTPUT_ROOT
        self.emit_glb = emit_glb

    def build(self, plan: DesignPlan) -> "CADBuildResult":
        """Run all enabled CAD operations in order and aggregate.

        For each emitted FeatureOp, also synthesize an incremental GLB
        snapshot under ``output/{run_id}/{candidate_id}/{op_id}.glb`` and
        populate the ``preview_glb_url`` field so the frontend GLTFLoader
        can fetch it.
        """
        if not plan.cad_operations:
            return CADBuildResult(
                candidate_id=self.candidate_id,
                feature_ops=[],
                cadquery_script="",
                success=False,
                error="No CAD operations in plan.",
            )

        # Lazy import — incremental_glb pulls trimesh+shapely; we keep the
        # CADBuilder importable in environments without those installed.
        accumulator = None
        op_dir: Optional[Path] = None
        if self.emit_glb:
            try:
                from src.cad.incremental_glb import BuildAccumulator
                accumulator = BuildAccumulator()
                op_dir = self.output_root / self.run_id / self.candidate_id
                op_dir.mkdir(parents=True, exist_ok=True)
            except Exception as exc:
                logger.warning(
                    f"[CADBuilder] GLB pipeline unavailable ({exc}); "
                    f"continuing without preview meshes."
                )
                self.emit_glb = False

        all_feature_ops: list[dict[str, Any]] = []
        scripts: list[str] = []
        for plan_op in plan.cad_operations:
            if not plan_op.enabled:
                continue
            try:
                expanded = self._expand_op(plan_op)
            except Exception as exc:
                return CADBuildResult(
                    candidate_id=self.candidate_id,
                    feature_ops=all_feature_ops,
                    cadquery_script="\n".join(scripts),
                    success=False,
                    error=f"Skill expansion failed for {plan_op.skill_key}: {exc}",
                )
            scripts.append(expanded.cadquery_script)
            for fop in expanded.feature_ops:
                fop["candidate_id"] = self.candidate_id
                # Generate an incremental GLB and stamp the URL onto the op
                if self.emit_glb and accumulator is not None and op_dir is not None:
                    self._attach_glb(fop, accumulator, op_dir)
                all_feature_ops.append(fop)

        return CADBuildResult(
            candidate_id=self.candidate_id,
            feature_ops=all_feature_ops,
            cadquery_script="\n\n# ── next op ──\n\n".join(scripts),
            success=True,
            error=None,
            metrics=self._estimate_metrics(plan, all_feature_ops, scripts),
        )

    def _attach_glb(
        self,
        fop: dict[str, Any],
        accumulator: Any,
        op_dir: Path,
    ) -> None:
        """Synthesize a per-op GLB and write its URL into the FeatureOp dict."""
        try:
            from src.cad.incremental_glb import export_op_glb
            path = export_op_glb(fop, accumulator, op_dir)
            # URL the frontend can fetch under the /runs static mount.
            fop["preview_glb_url"] = (
                f"/runs/{self.run_id}/{self.candidate_id}/{path.name}"
            )
        except Exception as exc:
            logger.warning(
                f"[CADBuilder] GLB synth failed for {fop.get('op_id')}: {exc}"
            )

    # ------------------------------------------------------------------

    def _expand_op(self, plan_op: CADOperation) -> "ExpandedSkillResult":
        if plan_op.skill_key not in SKILL_REGISTRY:
            raise KeyError(f"Unknown skill: {plan_op.skill_key}")
        entry = SKILL_REGISTRY[plan_op.skill_key]
        input_obj = entry.input_model(**plan_op.params)
        output_obj = entry.run(input_obj)

        # Skill output models all expose .cadquery_script and .feature_ops
        return ExpandedSkillResult(
            cadquery_script=getattr(output_obj, "cadquery_script", ""),
            feature_ops=list(getattr(output_obj, "feature_ops", [])),
            derived=dict(getattr(output_obj, "derived", {})),
        )

    def _estimate_metrics(
        self,
        plan: DesignPlan,
        feature_ops: list[dict[str, Any]],
        scripts: list[str],
    ) -> dict[str, Any]:
        """Quick metrics for verifier seeding. Real numbers come post-execution."""
        return {
            "bbox_mm": [
                plan.dimensions.max_length_mm,
                plan.dimensions.max_width_mm,
                plan.dimensions.max_height_mm,
            ],
            "op_count": len(feature_ops),
            "script_lines": sum(s.count("\n") for s in scripts),
            "validation_passed": True,
            "manifold": True,
        }


class CADBuildResult:
    """Returned from CADBuilder.build."""

    __slots__ = (
        "candidate_id", "feature_ops", "cadquery_script",
        "success", "error", "metrics",
    )

    def __init__(
        self,
        candidate_id: str,
        feature_ops: list[dict[str, Any]],
        cadquery_script: str,
        success: bool,
        error: Optional[str],
        metrics: Optional[dict[str, Any]] = None,
    ) -> None:
        self.candidate_id = candidate_id
        self.feature_ops = feature_ops
        self.cadquery_script = cadquery_script
        self.success = success
        self.error = error
        self.metrics = metrics or {}


class ExpandedSkillResult:
    """Internal helper: what one skill expansion returns."""

    __slots__ = ("cadquery_script", "feature_ops", "derived")

    def __init__(
        self,
        cadquery_script: str,
        feature_ops: list[dict[str, Any]],
        derived: dict[str, Any],
    ) -> None:
        self.cadquery_script = cadquery_script
        self.feature_ops = feature_ops
        self.derived = derived
