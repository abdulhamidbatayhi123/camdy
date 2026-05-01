"""Pydantic models for expert skill routing and engineering context capsules."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


ExpertRole = Literal[
    "design_engineer",
    "physics_engineer",
    "system_engineer",
    "manufacturing_engineer",
    "dimensional_engineer",
]


ALL_EXPERT_ROLES: tuple[ExpertRole, ...] = (
    "design_engineer",
    "physics_engineer",
    "system_engineer",
    "manufacturing_engineer",
    "dimensional_engineer",
)


class ExpertSkillSelection(BaseModel):
    """One selected expert skill and why it is relevant for the current request."""

    role: ExpertRole = Field(description="Selected expert role")
    reason: str = Field(description="Why this role is needed for this request")
    priority: int = Field(
        default=3,
        ge=1,
        le=5,
        description="Priority order where 1 is highest",
    )


class SkillRoutingPlan(BaseModel):
    """Routing decision that selects a bounded set of expert skills."""

    selected_skills: list[ExpertSkillSelection] = Field(
        default_factory=list,
        description="Selected expert skill roles in priority order",
    )
    omitted_skills: list[str] = Field(
        default_factory=list,
        description="Roles not selected because they add limited value for this request",
    )
    routing_summary: str = Field(
        default="",
        description="Brief explanation of the routing decision",
    )


class ExpertSkillCapsule(BaseModel):
    """Engineering capsule produced by one expert role."""

    role: ExpertRole = Field(description="Role that produced this capsule")
    summary: str = Field(description="Primary analysis summary from this expert")

    key_dimensions: list[str] = Field(default_factory=list)
    engineering_constraints: list[str] = Field(default_factory=list)
    physics_checks: list[str] = Field(default_factory=list)
    manufacturability_checks: list[str] = Field(default_factory=list)
    system_considerations: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    verification_steps: list[str] = Field(default_factory=list)
    cadquery_guidance: list[str] = Field(default_factory=list)

    confidence: float = Field(
        default=0.7,
        ge=0.0,
        le=1.0,
        description="Self-reported confidence for this capsule",
    )


class SkillRouterResult(BaseModel):
    """Merged result from routed expert skills."""

    routing_plan: SkillRoutingPlan
    capsules: list[ExpertSkillCapsule] = Field(default_factory=list)

    merged_summary: str = ""
    critical_constraints: list[str] = Field(default_factory=list)
    critical_risks: list[str] = Field(default_factory=list)
    verification_focus: list[str] = Field(default_factory=list)
    cadquery_focus: list[str] = Field(default_factory=list)

    def to_context_block(self) -> str:
        """Render a compact but information-rich context block for downstream agents."""
        lines: list[str] = []
        selected = [s.role for s in self.routing_plan.selected_skills]
        lines.append("Expert Skill Routing")
        lines.append(f"Selected roles: {', '.join(selected) if selected else 'none'}")

        if self.merged_summary:
            lines.append("Merged Summary:")
            lines.append(self.merged_summary)

        if self.critical_constraints:
            lines.append("Critical Constraints:")
            for item in self.critical_constraints:
                lines.append(f"- {item}")

        if self.critical_risks:
            lines.append("Critical Risks:")
            for item in self.critical_risks:
                lines.append(f"- {item}")

        if self.verification_focus:
            lines.append("Verification Focus:")
            for item in self.verification_focus:
                lines.append(f"- {item}")

        if self.cadquery_focus:
            lines.append("CadQuery Focus:")
            for item in self.cadquery_focus:
                lines.append(f"- {item}")

        return "\n".join(lines).strip()
