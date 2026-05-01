"""Skill: facing pass — levels the top of the stock to a target Z height.

Almost every CNC job starts with a facing pass to ensure a flat reference
surface. This is the seed CAM skill that proves the pattern.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


# ============================================================================
# Schemas
# ============================================================================


class FacingInput(BaseModel):
    stock_length_mm: float = Field(gt=0, description="Stock dimension along X")
    stock_width_mm: float = Field(gt=0, description="Stock dimension along Y")
    stock_top_z_mm: float = Field(description="Current top Z of the stock")
    target_z_mm: float = Field(description="Z height after facing")

    tool_diameter_mm: float = Field(gt=0.5, le=80.0)
    tool_flutes: int = Field(default=2, ge=1, le=8)

    stepover_ratio: float = Field(
        default=0.6, gt=0.0, le=0.95,
        description="Tool stepover as fraction of tool diameter"
    )
    depth_per_pass_mm: float = Field(
        default=0.5, gt=0.0, le=10.0,
        description="Z-step per pass; multiple passes if needed"
    )

    feed_mm_per_min: float = Field(default=600.0, gt=0.0, le=10000.0)
    plunge_mm_per_min: float = Field(default=200.0, gt=0.0, le=5000.0)
    spindle_rpm: float = Field(default=8000.0, gt=0.0, le=30000.0)

    safe_z_mm: float = Field(default=5.0, ge=1.0, description="Rapid-travel Z above stock")

    pattern: Literal["zigzag", "parallel", "spiral"] = Field(default="zigzag")

    @field_validator("target_z_mm")
    @classmethod
    def target_below_top(cls, v: float, info) -> float:
        # Validation against stock_top_z_mm happens in run() since we need both fields.
        return v


class ToolpathSegment(BaseModel):
    """One linear move in the toolpath."""
    move: Literal["rapid", "feed", "plunge"]
    x: float
    y: float
    z: float


class FacingOutput(BaseModel):
    segments: list[ToolpathSegment]
    total_passes: int
    estimated_seconds: float
    warnings: list[str] = Field(default_factory=list)
    summary: dict = Field(default_factory=dict)


# ============================================================================
# Implementation
# ============================================================================


def run(input_data: FacingInput) -> FacingOutput:
    """Generate a facing toolpath. Pure function, deterministic."""
    if input_data.target_z_mm >= input_data.stock_top_z_mm:
        raise ValueError(
            f"target_z_mm ({input_data.target_z_mm}) must be below "
            f"stock_top_z_mm ({input_data.stock_top_z_mm})"
        )

    total_depth = input_data.stock_top_z_mm - input_data.target_z_mm
    passes = max(1, int(-(-total_depth // input_data.depth_per_pass_mm)))  # ceil div

    stepover = input_data.tool_diameter_mm * input_data.stepover_ratio
    half_tool = input_data.tool_diameter_mm / 2

    # Operate centered on origin: stock spans [-L/2, L/2] × [-W/2, W/2]
    x_min = -input_data.stock_length_mm / 2 + half_tool
    x_max = +input_data.stock_length_mm / 2 - half_tool
    y_min = -input_data.stock_width_mm / 2 + half_tool
    y_max = +input_data.stock_width_mm / 2 - half_tool

    segments: list[ToolpathSegment] = []

    # Rapid to safe Z above start
    segments.append(ToolpathSegment(move="rapid", x=x_min, y=y_min, z=input_data.safe_z_mm))

    for pass_index in range(passes):
        depth_this_pass = min(
            input_data.depth_per_pass_mm,
            total_depth - pass_index * input_data.depth_per_pass_mm,
        )
        z_target = input_data.stock_top_z_mm - (pass_index + 1) * input_data.depth_per_pass_mm
        z_target = max(z_target, input_data.target_z_mm)  # clamp last pass

        # Plunge to depth
        segments.append(ToolpathSegment(move="rapid", x=x_min, y=y_min, z=input_data.safe_z_mm))
        segments.append(ToolpathSegment(move="plunge", x=x_min, y=y_min, z=z_target))

        # Zigzag rows along X, stepping in Y
        y = y_min
        going_right = True
        while y <= y_max + 1e-6:
            if going_right:
                segments.append(ToolpathSegment(move="feed", x=x_max, y=y, z=z_target))
            else:
                segments.append(ToolpathSegment(move="feed", x=x_min, y=y, z=z_target))
            y += stepover
            if y <= y_max + 1e-6:
                end_x = x_max if going_right else x_min
                segments.append(ToolpathSegment(move="feed", x=end_x, y=y, z=z_target))
            going_right = not going_right

        # Retract
        segments.append(
            ToolpathSegment(
                move="rapid",
                x=segments[-1].x,
                y=segments[-1].y,
                z=input_data.safe_z_mm,
            )
        )

    # Time estimate (ballpark): sum of feed distances / feedrate
    feed_dist = 0.0
    for i in range(1, len(segments)):
        a, b = segments[i - 1], segments[i]
        if b.move == "feed":
            feed_dist += ((b.x - a.x) ** 2 + (b.y - a.y) ** 2 + (b.z - a.z) ** 2) ** 0.5
    estimated_seconds = (feed_dist / max(input_data.feed_mm_per_min, 1.0)) * 60.0
    estimated_seconds += passes * 2.0  # plunge + rapid overhead per pass

    warnings: list[str] = []
    if input_data.depth_per_pass_mm > input_data.tool_diameter_mm * 0.5:
        warnings.append(
            "depth_per_pass exceeds 50% of tool diameter — consider reducing for tool life."
        )
    if input_data.spindle_rpm < 4000 and input_data.tool_diameter_mm < 6.0:
        warnings.append("Spindle RPM may be low for small-diameter tool.")

    return FacingOutput(
        segments=segments,
        total_passes=passes,
        estimated_seconds=estimated_seconds,
        warnings=warnings,
        summary={
            "total_depth_mm": total_depth,
            "stepover_mm": stepover,
            "pattern": input_data.pattern,
            "tool_diameter_mm": input_data.tool_diameter_mm,
        },
    )
