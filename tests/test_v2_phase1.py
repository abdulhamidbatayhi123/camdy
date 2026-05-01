"""Camdy v2 Phase 1 smoke tests.

Exercises the new contracts and skill registry without depending on the LLM
or any external service. These tests are the regression floor for the v2
backend consolidation.
"""

from __future__ import annotations

import pytest

from src.models.build_events import (
    BuildCompleteEvent,
    FeatureOpEvent,
    PlanProposedEvent,
    serialize_event,
)
from src.models.design_plan import (
    CADOperation,
    CAMStep,
    CAMStrategy,
    DesignPlan,
    DimensionEnvelope,
    EntryMode,
    MaterialChoice,
    PlanPatch,
    PlanPatchBatch,
    ProcessRecommendation,
    RigorProfile,
    apply_patch,
    apply_patch_batch,
)
from src.skills import SKILL_REGISTRY, get_skill
from src.skills.cad.bracket_lightweight import BracketInput, run as bracket_run
from src.skills.cad.gear_spur import SpurGearInput, run as gear_run
from src.skills.cam.facing import FacingInput, run as facing_run


# ---------------------------------------------------------------------------
# Skill registry & seed skills
# ---------------------------------------------------------------------------


class TestSkillRegistry:
    def test_seed_skills_are_registered(self):
        assert "gear.spur" in SKILL_REGISTRY
        assert "bracket.lightweight" in SKILL_REGISTRY
        assert "cam.facing" in SKILL_REGISTRY

    def test_get_skill_returns_metadata(self):
        skill = get_skill("gear.spur")
        assert skill.category == "cad"
        assert "gear" in skill.applicable_part_types

    def test_unknown_skill_raises(self):
        with pytest.raises(KeyError):
            get_skill("does.not.exist")


class TestGearSpurSkill:
    def test_run_produces_script_and_ops(self):
        out = gear_run(SpurGearInput(
            module_mm=2.0, teeth=20, face_width_mm=10, bore_diameter_mm=12,
        ))
        assert "import cadquery" in out.cadquery_script
        assert len(out.feature_ops) >= 4
        assert out.derived["pitch_diameter_mm"] == 40.0
        assert out.derived["outer_diameter_mm"] == 44.0  # pd + 2*module

    def test_keyway_adds_extra_op(self):
        without = gear_run(SpurGearInput(
            module_mm=2.0, teeth=20, face_width_mm=10, bore_diameter_mm=12,
        ))
        with_kw = gear_run(SpurGearInput(
            module_mm=2.0, teeth=20, face_width_mm=10, bore_diameter_mm=12,
            keyway_width_mm=4.0, keyway_depth_mm=2.0,
        ))
        assert len(with_kw.feature_ops) == len(without.feature_ops) + 1


class TestBracketSkill:
    def test_basic_bracket(self):
        out = bracket_run(BracketInput(
            leg_a_length_mm=60, leg_b_length_mm=80, width_mm=30, thickness_mm=5,
        ))
        assert out.derived["mass_g_estimate"] > 0
        assert any(op["op_type"] == "extrude" for op in out.feature_ops)


class TestFacingSkill:
    def test_facing_geometry(self):
        out = facing_run(FacingInput(
            stock_length_mm=100, stock_width_mm=80,
            stock_top_z_mm=10, target_z_mm=9,
            tool_diameter_mm=6,
        ))
        assert out.total_passes >= 1
        assert out.estimated_seconds > 0
        # G0 rapid + at least one feed move + final retract
        moves = [s.move for s in out.segments]
        assert "rapid" in moves and "feed" in moves


# ---------------------------------------------------------------------------
# DesignPlan + PlanPatch
# ---------------------------------------------------------------------------


def _basic_plan() -> DesignPlan:
    return DesignPlan(
        plan_id="plan_01",
        part_name="Test Gear",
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


class TestDesignPlan:
    def test_summary_keys(self):
        plan = _basic_plan()
        s = plan.summary()
        assert s["plan_id"] == "plan_01"
        assert s["material"] == "Aluminum 6061"
        assert s["process"] == "cnc_3axis"
        assert s["cad_ops"][0]["skill"] == "gear.spur"

    def test_set_patch_changes_field_and_increments_revision(self):
        plan = _basic_plan()
        new_plan = apply_patch(plan, PlanPatch(
            op="set", path="material.display_name", value="Steel 1018",
        ))
        assert new_plan.material.display_name == "Steel 1018"
        assert new_plan.revision == plan.revision + 1

    def test_lock_and_unlock(self):
        plan = _basic_plan()
        locked = apply_patch(plan, PlanPatch(op="lock"))
        assert locked.is_locked is True
        unlocked = apply_patch(locked, PlanPatch(op="unlock"))
        assert unlocked.is_locked is False

    def test_add_remove_cad_op(self):
        plan = _basic_plan()
        added = apply_patch(plan, PlanPatch(
            op="add_cad_op",
            value={
                "op_id": "op_02", "title": "Bonus", "skill_key": "gear.spur",
                "params": {}, "notes": "", "enabled": True,
            },
        ))
        assert len(added.cad_operations) == 2
        removed = apply_patch(added, PlanPatch(op="remove_cad_op", op_id="op_02"))
        assert len(removed.cad_operations) == 1

    def test_batch_apply_atomic(self):
        plan = _basic_plan()
        batch = PlanPatchBatch(plan_id="plan_01", patches=[
            PlanPatch(op="set", path="material.display_name", value="Steel"),
            PlanPatch(op="lock"),
        ])
        new_plan = apply_patch_batch(plan, batch)
        assert new_plan.material.display_name == "Steel"
        assert new_plan.is_locked is True

    def test_patch_with_wrong_plan_id_rejected(self):
        plan = _basic_plan()
        batch = PlanPatchBatch(plan_id="plan_99", patches=[PlanPatch(op="lock")])
        with pytest.raises(ValueError):
            apply_patch_batch(plan, batch)


# ---------------------------------------------------------------------------
# Build event protocol
# ---------------------------------------------------------------------------


class TestBuildEvents:
    def test_feature_op_serialization(self):
        evt = FeatureOpEvent(
            op_id="op_01", op_index=0,
            op_type="extrude", title="Extrude blank",
        )
        wire = serialize_event(evt)
        assert wire["event_type"] == "feature_op"
        assert wire["payload"]["op_id"] == "op_01"
        assert wire["payload"]["op_type"] == "extrude"

    def test_plan_proposed_serialization(self):
        plan = _basic_plan()
        evt = PlanProposedEvent(plan=plan.model_dump(mode="json"))
        wire = serialize_event(evt)
        assert wire["event_type"] == "plan_proposed"
        assert wire["payload"]["plan"]["plan_id"] == "plan_01"

    def test_build_complete_minimum_fields(self):
        evt = BuildCompleteEvent(
            winner_candidate_id="cand_01",
            artifacts={"step": "/runs/abc/final.step"},
        )
        wire = serialize_event(evt)
        assert wire["event_type"] == "build_complete"
        assert wire["payload"]["winner_candidate_id"] == "cand_01"


# ---------------------------------------------------------------------------
# CAD + CAM builders (no LLM)
# ---------------------------------------------------------------------------


class TestBuilders:
    def test_cad_builder_runs_skill_and_aggregates(self):
        from src.agents.cad_builder import CADBuilder
        plan = _basic_plan()
        plan.is_locked = True
        result = CADBuilder().build(plan)
        assert result.success is True
        assert len(result.feature_ops) >= 4
        assert "import cadquery" in result.cadquery_script

    def test_cam_builder_emits_gcode(self):
        from src.agents.cam_builder import CAMBuilder
        plan = _basic_plan()
        plan.cam_strategy = CAMStrategy(
            stock_dimensions_mm=(60.0, 60.0, 20.0),
            steps=[CAMStep(
                step_id="cam_01", title="Facing",
                skill_key="cam.facing", tool_key="em_flat_6mm_2fl",
                params={"depth_per_pass_mm": 0.5, "stepover_ratio": 0.6},
            )],
            post_processor="grbl",
        )
        plan.is_locked = True
        result = CAMBuilder().build(plan)
        assert result.success is True
        assert "G21" in result.gcode  # millimeters
        assert "M30" in result.gcode  # end of program
        assert result.summary["estimated_minutes"] > 0
