"""Pydantic models for design requirements and briefs.

These models define the structured output of the Planner agent,
capturing all design parameters, constraints, and objectives
extracted from natural language user prompts.
"""

from __future__ import annotations
from typing import Optional
from pydantic import BaseModel, Field


class GeometricParameter(BaseModel):
    """A single geometric parameter with name, value, and unit."""
    name: str = Field(description="Parameter name (e.g., 'number_of_teeth', 'module', 'bore_diameter')")
    value: float = Field(description="Numeric value of the parameter")
    unit: str = Field(default="mm", description="Unit of measurement (mm, deg, etc.)")
    tolerance: Optional[float] = Field(default=None, description="Tolerance value (+/- in same unit), if specified")


class FunctionalRequirement(BaseModel):
    """A functional requirement describing what the part must do."""
    description: str = Field(description="Clear description of the functional requirement")
    priority: str = Field(
        default="required",
        description="Priority level: 'required', 'preferred', or 'optional'"
    )


class ManufacturingConstraint(BaseModel):
    """A manufacturing constraint that limits the design space."""
    constraint_type: str = Field(
        description="Type of constraint: 'min_wall_thickness', 'max_overhang', "
                    "'surface_finish', 'material', 'machining_access', etc."
    )
    description: str = Field(description="Human-readable description of the constraint")
    value: Optional[float] = Field(default=None, description="Numeric value if applicable")
    unit: Optional[str] = Field(default=None, description="Unit if applicable")


class DesignBrief(BaseModel):
    """Complete output of the Planner agent.
    
    Combines geometric parameters, functional requirements, manufacturing 
    constraints, and design objectives into a structured brief that guides 
    the Generator agents.
    """
    part_name: str = Field(description="Descriptive name for the part (e.g., 'Spur Gear')")
    part_type: str = Field(
        description="Category of part: 'gear', 'shaft', 'bracket', 'housing', "
                    "'plate', 'flange', 'bushing', 'custom', etc."
    )
    description: str = Field(
        description="Concise technical description of the part and its purpose"
    )
    
    # Core design data
    geometric_parameters: list[GeometricParameter] = Field(
        default_factory=list,
        description="All extracted geometric parameters with values and units"
    )
    functional_requirements: list[FunctionalRequirement] = Field(
        default_factory=list,
        description="Functional requirements the design must satisfy"
    )
    manufacturing_constraints: list[ManufacturingConstraint] = Field(
        default_factory=list,
        description="Manufacturing constraints limiting the design"
    )
    
    # Design guidance
    material_suggestion: Optional[str] = Field(
        default=None,
        description="Suggested material if mentioned or inferable (e.g., 'steel', 'aluminum')"
    )
    design_notes: str = Field(
        default="",
        description="Additional design notes, assumptions, or clarifications"
    )
    cadquery_hints: list[str] = Field(
        default_factory=list,
        description="Specific CadQuery API hints relevant to this part type "
                    "(e.g., 'use revolve for rotational symmetry', 'use polygon for gear teeth')"
    )

    def get_param(self, name: str) -> Optional[float]:
        """Get a geometric parameter value by name."""
        for p in self.geometric_parameters:
            if p.name.lower() == name.lower():
                return p.value
        return None

class PlannerResponse(BaseModel):
    """Interactive response from the Planner agent.
    
    If information is missing or ambiguous, needs_clarification is True
    and clarification_question is populated.
    Otherwise, the design_brief is populated.
    """
    needs_clarification: bool = Field(
        description="True if the prompt is missing critical information or is ambiguous"
    )
    clarification_question: Optional[str] = Field(
        default=None,
        description="If needs_clarification is true, the question to ask the user"
    )
    suggestions: list[str] = Field(
        default_factory=list,
        description="Optional list of suggested answers for the clarification question"
    )
    design_brief: Optional[DesignBrief] = Field(
        default=None,
        description="If needs_clarification is false, the finalized DesignBrief"
    )

