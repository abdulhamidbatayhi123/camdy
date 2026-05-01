"""Pydantic models for the CAM (Computer-Aided Manufacturing) pipeline.

These models define the structured I/O for the CAM closed-loop:
  CAM Planner → MachiningStrategy
  CAM Generator → (uses toolpath.py + gcode.py)
  CAM Evaluator → CAMEvaluationReport
  (If issues) → CAMImprovementPlan → back to CAM Generator
"""

from __future__ import annotations
from typing import Optional
from pydantic import BaseModel, Field


# ── Material Database ────────────────────────────────────────────────────

class MaterialProfile(BaseModel):
    """Cutting parameters for a specific material."""
    name: str = Field(description="Material name (e.g., 'aluminum_6061')")
    display_name: str = Field(description="Human-readable name")
    
    # Cutting parameters (for carbide end mills)
    surface_speed: float = Field(description="Recommended surface speed in m/min")
    feed_per_tooth: float = Field(description="Feed per tooth in mm")
    max_depth_of_cut: float = Field(description="Max axial depth of cut in mm")
    max_stepover_ratio: float = Field(default=0.5, description="Max radial stepover as fraction of tool diameter")


# Material presets
MATERIAL_LIBRARY: dict[str, MaterialProfile] = {
    "aluminum_6061": MaterialProfile(
        name="aluminum_6061", display_name="Aluminum 6061-T6",
        surface_speed=200, feed_per_tooth=0.05, max_depth_of_cut=3.0, max_stepover_ratio=0.5,
    ),
    "mild_steel": MaterialProfile(
        name="mild_steel", display_name="Mild Steel (1018)",
        surface_speed=80, feed_per_tooth=0.04, max_depth_of_cut=1.5, max_stepover_ratio=0.4,
    ),
    "stainless_steel": MaterialProfile(
        name="stainless_steel", display_name="Stainless Steel 304",
        surface_speed=50, feed_per_tooth=0.03, max_depth_of_cut=1.0, max_stepover_ratio=0.3,
    ),
    "brass": MaterialProfile(
        name="brass", display_name="Brass C360",
        surface_speed=150, feed_per_tooth=0.06, max_depth_of_cut=2.5, max_stepover_ratio=0.5,
    ),
    "plastic_abs": MaterialProfile(
        name="plastic_abs", display_name="ABS Plastic",
        surface_speed=300, feed_per_tooth=0.08, max_depth_of_cut=5.0, max_stepover_ratio=0.6,
    ),
    "wood": MaterialProfile(
        name="wood", display_name="Hardwood",
        surface_speed=400, feed_per_tooth=0.1, max_depth_of_cut=6.0, max_stepover_ratio=0.6,
    ),
}

def get_material(name: str) -> MaterialProfile:
    """Get a material profile by name, defaulting to aluminum."""
    return MATERIAL_LIBRARY.get(name, MATERIAL_LIBRARY["aluminum_6061"])


# ── CAM Planner Output ──────────────────────────────────────────────────

class ToolSelection(BaseModel):
    """A CNC tool selected for an operation."""
    tool_number: int = Field(description="Tool number in the machine magazine")
    tool_type: str = Field(description="Tool type: 'end_mill', 'ball_end', 'drill', 'face_mill'")
    diameter: float = Field(description="Tool diameter in mm")
    flute_count: int = Field(default=2, description="Number of flutes")
    description: str = Field(default="", description="Human-readable description")


class MachiningOperation(BaseModel):
    """A single machining operation in the strategy."""
    operation_id: int = Field(description="Sequential operation number")
    operation_type: str = Field(
        description="Type: 'facing', 'roughing', 'finishing', 'pocketing', "
                    "'contouring', 'drilling', 'chamfering'"
    )
    description: str = Field(description="What this operation achieves")
    tool: ToolSelection = Field(description="Tool to use for this operation")
    
    # Cutting parameters
    spindle_speed: int = Field(description="Spindle speed in RPM")
    feed_rate: float = Field(description="Feed rate in mm/min")
    plunge_rate: float = Field(description="Plunge feed rate in mm/min")
    depth_of_cut: float = Field(description="Axial depth of cut per pass in mm")
    stepover: float = Field(description="Radial stepover in mm")
    
    # Geometry hints
    target_z: Optional[float] = Field(default=None, description="Target Z depth for this operation")
    notes: str = Field(default="", description="Additional notes for the generator")


class MachiningStrategy(BaseModel):
    """Complete machining strategy output from the CAM Planner Agent."""
    material: str = Field(description="Workpiece material identifier")
    workholding: str = Field(
        default="vise",
        description="Work holding method: 'vise', 'fixture', 'vacuum_table'"
    )
    coordinate_system: str = Field(
        default="top_center",
        description="Work coordinate origin: 'top_center', 'top_corner', 'bottom_center'"
    )
    
    operations: list[MachiningOperation] = Field(
        description="Ordered list of machining operations"
    )
    
    total_tools: int = Field(description="Number of unique tools used")
    estimated_time_minutes: float = Field(
        default=0.0, description="Rough time estimate in minutes"
    )
    strategy_notes: str = Field(
        default="", description="Overall strategy rationale and notes"
    )


# ── CAM Evaluator Output ────────────────────────────────────────────────

class GCodeIssue(BaseModel):
    """A specific issue found in the generated G-code."""
    severity: str = Field(
        description="Issue severity: 'critical' (will crash/damage), "
                    "'warning' (suboptimal), 'info' (suggestion)"
    )
    category: str = Field(
        description="Issue category: 'collision', 'tool_access', 'feed_rate', "
                    "'spindle', 'depth_of_cut', 'missing_operation', 'syntax'"
    )
    description: str = Field(description="Detailed description of the issue")
    line_number: Optional[int] = Field(
        default=None, description="G-code line number where the issue occurs"
    )
    fix_suggestion: str = Field(
        default="", description="Suggested fix for this issue"
    )


class CAMEvaluationReport(BaseModel):
    """Evaluation report produced by the CAM Evaluator Agent."""
    iteration: int = Field(description="CAM iteration number")
    
    # Overall assessment
    is_valid: bool = Field(description="Whether the G-code is safe to run")
    overall_quality: float = Field(
        description="Overall quality score 0-10"
    )
    
    # Issues found
    issues: list[GCodeIssue] = Field(
        default_factory=list,
        description="List of issues found in the G-code"
    )
    
    # Metrics
    total_cutting_moves: int = Field(default=0, description="Number of G1 cutting moves")
    total_rapid_moves: int = Field(default=0, description="Number of G0 rapid moves")
    estimated_time_minutes: float = Field(default=0.0, description="Estimated machining time")
    total_tool_changes: int = Field(default=0, description="Number of tool changes")
    
    # Qualitative
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    summary: str = Field(default="", description="Overall evaluation summary")


# ── CAM Improvement Plan ────────────────────────────────────────────────

class CAMImprovementPlan(BaseModel):
    """Improvement plan for the next CAM iteration."""
    iteration: int = Field(description="Target iteration number")
    
    critical_fixes: list[str] = Field(
        default_factory=list,
        description="Critical fixes that must be applied"
    )
    parameter_changes: list[str] = Field(
        default_factory=list,
        description="Specific parameter adjustments (speeds, feeds, depths)"
    )
    strategy_changes: list[str] = Field(
        default_factory=list,
        description="Changes to machining strategy or operation sequence"
    )
    
    summary: str = Field(
        default="",
        description="Overall improvement plan summary"
    )
