"""Unit tests for skill-router helper behavior (no network calls)."""

from src.models.design import DesignBrief, GeometricParameter
from src.agents.skill_router import ExpertSkillRouter


def test_dedup_limited_preserves_order_and_limit():
    values = ["A", "b", "A", "B", "c", "", "d"]
    result = ExpertSkillRouter._dedup_limited(values, limit=3)
    assert result == ["A", "b", "c"]


def test_truncate_text_applies_ellipsis():
    text = "0123456789"
    result = ExpertSkillRouter._truncate_text(text, max_chars=7)
    assert result == "0123..."


def test_truncate_text_no_change_when_short():
    text = "short"
    result = ExpertSkillRouter._truncate_text(text, max_chars=20)
    assert result == text


def test_policy_select_roles_includes_physics_when_load_specified():
    brief = DesignBrief(
        part_name="Loaded Bracket",
        part_type="bracket",
        description="Bracket must withstand high torque and vibration",
        geometric_parameters=[GeometricParameter(name="width", value=80, unit="mm")],
    )
    roles = ExpertSkillRouter.policy_select_roles(
        user_prompt="Design a bracket for 500N load with vibration",
        brief=brief,
    )
    role_names = {r.role for r in roles}
    assert "design_engineer" in role_names
    assert "physics_engineer" in role_names
    assert "manufacturing_engineer" in role_names


def test_policy_select_roles_includes_dimensional_for_tolerance():
    brief = DesignBrief(
        part_name="Precision Sleeve",
        part_type="bushing",
        description="Tight fitting sleeve",
        geometric_parameters=[
            GeometricParameter(name="inner_diameter", value=12, unit="mm", tolerance=0.01),
            GeometricParameter(name="outer_diameter", value=16, unit="mm"),
        ],
    )
    roles = ExpertSkillRouter.policy_select_roles(
        user_prompt="Need precise fit with tolerance control",
        brief=brief,
    )
    role_names = {r.role for r in roles}
    assert "design_engineer" in role_names
    assert "dimensional_engineer" in role_names
