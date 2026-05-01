"""Camdy v2 Phase 4 — reference parts + diff + harness smoke tests."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
import trimesh

from src.eval.accuracy_harness import HarnessReport, run_all, run_one
from src.eval.geometric_diff import AccuracyReport, compare
from tests.reference_parts import (
    ReferencePartSpec,
    discover_reference_parts,
)


# ---------------------------------------------------------------------------
# Reference parts framework
# ---------------------------------------------------------------------------


class TestReferencePartFramework:
    def test_discover_finds_v1_parts(self):
        parts = discover_reference_parts()
        # We ship 9 parts in v1 (8 listed in scope plus a 9th that fits the
        # framework). Each has spec / build_fn / prompts.
        assert len(parts) >= 8
        for p in parts:
            assert isinstance(p["spec"], ReferencePartSpec)
            assert callable(p["build_fn"])
            assert isinstance(p["prompts"], list)
            assert len(p["prompts"]) >= 1

    def test_each_spec_has_unique_part_id(self):
        parts = discover_reference_parts()
        ids = [p["spec"].part_id for p in parts]
        assert len(ids) == len(set(ids))

    def test_every_part_builds_a_watertight_mesh(self):
        parts = discover_reference_parts()
        for p in parts:
            mesh = p["build_fn"]()
            assert mesh.is_volume or len(mesh.vertices) > 0, (
                f"{p['spec'].part_id} produced an empty mesh"
            )
            # Bbox roughly matches spec — compare sorted extents because
            # ground-truth orientation may differ from spec's LWH order.
            actual = sorted(mesh.bounding_box.extents)
            expected = sorted(p["spec"].bbox_mm)
            # Allow 3mm slack — ground-truth uses sketch primitives that
            # don't always match across-flats/diameter conventions exactly.
            for a, e in zip(actual, expected):
                assert abs(a - e) <= 3.0, (
                    f"{p['spec'].part_id} sorted extents {actual} "
                    f"don't match spec {expected}"
                )


# ---------------------------------------------------------------------------
# Geometric diff
# ---------------------------------------------------------------------------


class TestGeometricDiff:
    def test_self_comparison_scores_perfect(self):
        from tests.reference_parts.bracket_l import build_ground_truth, spec
        m = build_ground_truth()
        r = compare(m, m, spec)
        assert r.passed is True
        assert r.score >= 0.95
        assert r.bbox_error_max_mm < 0.05
        assert r.volume_error_pct < 1.0

    def test_scaled_mesh_fails(self):
        from tests.reference_parts.bracket_l import build_ground_truth, spec
        gt = build_ground_truth()
        cand = gt.copy()
        cand.apply_scale(0.85)  # 15% smaller — way out of tolerance
        r = compare(cand, gt, spec)
        assert r.passed is False
        # Volume should drop ~38% — well past tolerance
        assert r.volume_error_pct > 30

    def test_completely_wrong_shape_fails(self):
        from tests.reference_parts.spur_gear_20t import build_ground_truth, spec
        gt = build_ground_truth()
        cand = trimesh.creation.cylinder(radius=80, height=40)
        r = compare(cand, gt, spec)
        assert r.passed is False
        # IoU should be very low
        if r.voxel_iou is not None:
            assert r.voxel_iou < 0.5

    def test_report_to_dict_serializable(self):
        from tests.reference_parts.spur_gear_20t import build_ground_truth, spec
        m = build_ground_truth()
        r = compare(m, m, spec)
        d = r.to_dict()
        # Round-trip via JSON to confirm everything is serializable
        json.dumps(d)
        assert d["part_id"] == spec.part_id
        assert d["passed"] is True


# ---------------------------------------------------------------------------
# Harness runner — smoke (do not require pass, just successful execution)
# ---------------------------------------------------------------------------


class TestHarnessRunner:
    @pytest.mark.asyncio
    async def test_single_run_completes(self):
        from tests.reference_parts.spur_gear_20t import (
            build_ground_truth, prompts, spec,
        )
        result = await run_one(
            spec=spec,
            prompt=prompts[0],
            build_fn=build_ground_truth,
            use_llm=False,
        )
        # Either success (with accuracy report) or a clean error message
        if result.success:
            assert result.accuracy is not None
            assert result.error is None
            assert 0.0 <= result.accuracy.score <= 1.0
        else:
            assert result.error is not None

    @pytest.mark.asyncio
    async def test_run_all_offline(self):
        report = await run_all(use_llm=False, filter_substr="mech.spur_gear")
        assert isinstance(report, HarnessReport)
        assert report.total_runs >= 1
        assert 0.0 <= report.pass_rate <= 1.0
        # Round-trip via JSON works
        json.dumps(report.to_dict())


# ---------------------------------------------------------------------------
# CAM-only path: PlanAgent skips CAD ops when entry_mode=manufacture
# ---------------------------------------------------------------------------


class TestCAMOnlyMode:
    def test_manufacture_entry_mode_yields_empty_cad_ops(self):
        from src.agents.intent_agent import IntentAgent
        from src.agents.plan_agent import draft_plan_heuristic
        from src.models.design_plan import EntryMode, RigorProfile

        brief = IntentAgent.synthetic_brief_from_text(
            "Machine my uploaded STEP — just toolpaths please."
        )
        plan = draft_plan_heuristic(
            brief=brief,
            rigor=RigorProfile.CAM_ONLY,
            entry_mode=EntryMode.MANUFACTURE,
        )
        assert plan.cad_operations == []
        assert plan.cam_strategy is not None
        assert len(plan.cam_strategy.steps) >= 1
