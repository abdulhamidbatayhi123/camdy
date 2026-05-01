"""Camdy v2 Phase 3 — incremental GLB exporter + CADBuilder integration."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from src.cad.incremental_glb import BuildAccumulator, export_op_glb
from src.models.design_plan import (
    CADOperation,
    DesignPlan,
    DimensionEnvelope,
    MaterialChoice,
    ProcessRecommendation,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _circle_profile(r: float = 22.0, n: int = 48) -> list[list[float]]:
    pts = [[r * math.cos(2 * math.pi * i / n), r * math.sin(2 * math.pi * i / n)] for i in range(n)]
    pts.append(pts[0])
    return pts


def _basic_plan() -> DesignPlan:
    return DesignPlan(
        plan_id="plan_p3",
        part_name="Phase 3 Gear",
        part_type="gear",
        material=MaterialChoice(key="al_6061", display_name="Aluminum 6061"),
        dimensions=DimensionEnvelope(
            max_length_mm=50, max_width_mm=50, max_height_mm=15,
        ),
        process=ProcessRecommendation(method="cnc_3axis", rationale="test"),
        cad_operations=[CADOperation(
            op_id="op_01", title="Make gear", skill_key="gear.spur",
            params={
                "module_mm": 2, "teeth": 20,
                "face_width_mm": 10, "bore_diameter_mm": 12,
            },
        )],
    )


# ---------------------------------------------------------------------------
# Incremental GLB exporter
# ---------------------------------------------------------------------------


class TestIncrementalGLB:
    def test_sketch_op_emits_valid_glb(self, tmp_path: Path):
        op = {
            "op_id": "op_01",
            "op_type": "sketch",
            "title": "Sketch outer blank",
            "profile": _circle_profile(),
        }
        acc = BuildAccumulator()
        path = export_op_glb(op, acc, tmp_path)
        assert path.exists() and path.stat().st_size > 0
        assert path.read_bytes()[:4] == b"glTF"

    def test_extrude_op_grows_running_solid(self, tmp_path: Path):
        ops = [
            {"op_id": "op_01", "op_type": "sketch", "profile": _circle_profile()},
            {"op_id": "op_02", "op_type": "extrude", "profile": _circle_profile(), "distance_mm": 10},
        ]
        acc = BuildAccumulator()
        sizes = []
        for op in ops:
            path = export_op_glb(op, acc, tmp_path)
            sizes.append(path.stat().st_size)
        # The accumulated GLB after extrude should be at least as large as
        # the sketch-only GLB (more geometry).
        assert sizes[1] >= sizes[0]

    def test_pattern_and_hole_ops_dont_crash(self, tmp_path: Path):
        ops = [
            {"op_id": "op_01", "op_type": "extrude", "profile": _circle_profile(), "distance_mm": 10},
            {"op_id": "op_02", "op_type": "pattern_circular", "outer_radius_mm": 22, "height_mm": 10},
            {"op_id": "op_03", "op_type": "hole", "diameter_mm": 12, "depth_mm": 12},
            {"op_id": "op_04", "op_type": "fillet", "radius_mm": 1.0},
        ]
        acc = BuildAccumulator()
        for op in ops:
            path = export_op_glb(op, acc, tmp_path)
            assert path.exists()
            assert path.read_bytes()[:4] == b"glTF"

    def test_empty_accumulator_emits_sentinel_glb(self):
        """The empty-scene fallback should still produce a valid GLB."""
        acc = BuildAccumulator()
        glb = acc.snapshot_glb()
        assert glb[:4] == b"glTF"
        assert len(glb) > 0


# ---------------------------------------------------------------------------
# CADBuilder integration: preview_glb_url stamped onto each op
# ---------------------------------------------------------------------------


class TestCADBuilderGLB:
    def test_preview_glb_url_populated(self, tmp_path: Path):
        from src.agents.cad_builder import CADBuilder

        plan = _basic_plan()
        plan.is_locked = True

        builder = CADBuilder(
            candidate_id="cand_01",
            run_id="run_test",
            output_root=tmp_path,
        )
        result = builder.build(plan)

        assert result.success is True
        assert len(result.feature_ops) >= 4

        for op in result.feature_ops:
            assert "preview_glb_url" in op
            assert op["preview_glb_url"].startswith("/runs/run_test/cand_01/")
            assert op["preview_glb_url"].endswith(".glb")

        # Files actually exist on disk under the candidate dir
        candidate_dir = tmp_path / "run_test" / "cand_01"
        assert candidate_dir.exists()
        glbs = list(candidate_dir.glob("*.glb"))
        assert len(glbs) == len(result.feature_ops)
        # All files have the GLB magic header
        for p in glbs:
            assert p.read_bytes()[:4] == b"glTF"

    def test_emit_glb_false_skips_url(self, tmp_path: Path):
        from src.agents.cad_builder import CADBuilder

        plan = _basic_plan()
        plan.is_locked = True

        builder = CADBuilder(
            candidate_id="cand_02",
            run_id="run_test",
            output_root=tmp_path,
            emit_glb=False,
        )
        result = builder.build(plan)
        assert result.success is True
        # No URLs and no files
        for op in result.feature_ops:
            assert "preview_glb_url" not in op
        assert not (tmp_path / "run_test" / "cand_02").exists()
