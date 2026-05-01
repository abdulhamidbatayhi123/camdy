"""Concrete skill implementations using Flow Engineering BaseSkill interface.

These skills enforce Pydantic I/O contracts and use constrained decoding for all LLM calls.
"""

from __future__ import annotations

import logging
from typing import Type

from src.models.design import DesignBrief
from src.models.flow_skill import (
    BaseSkill,
    DesignBriefStrict,
    GeometryParametersOutput,
    GeometryFeature,
    JudgeCritiqueOutput,
    DesignViolation,
    MachineConstraints,
    ToolpathStrategyOutput,
)
from src.services.llm_service import ModelTier
from pydantic import BaseModel

logger = logging.getLogger(__name__)


class DesignerSkill(BaseSkill[DesignBriefStrict, GeometryParametersOutput]):
    """Designer Skill: Convert design brief constraints into geometry parameters.
    
    Input: DesignBriefStrict (strict constraints, NO code)
    Output: GeometryParametersOutput (mathematical features, NO code)
    
    Uses LLM with constrained decoding to guarantee output matches schema exactly.
    """

    def __init__(self, max_retries: int = 3):
        super().__init__(name="DesignerSkill", max_retries=max_retries)

    def input_schema(self) -> Type[DesignBriefStrict]:
        return DesignBriefStrict

    def output_schema(self) -> Type[GeometryParametersOutput]:
        return GeometryParametersOutput

    def execute(
        self,
        input_data: DesignBriefStrict,
        image_base64: str | None = None,
    ) -> GeometryParametersOutput:
        """Design skill execution with constrained LLM output.
        
        Converts design brief constraints into geometry parameters.
        All outputs are mathematical (dimensions, features, tolerances),
        never CAD code.
        """
        
        # Build prompt with strict constraints
        constraints_text = self._build_constraints_prompt(input_data)
        
        prompt = f"""You are a senior Design Engineer. Convert the following design brief into precise geometry parameters.

DESIGN BRIEF:
{constraints_text}

INSTRUCTIONS:
1. Extract ALL geometric parameters with exact values and tolerances.
2. Define feature list as structured geometric primitives (cylinders, boxes, etc.)
3. Provide coordinate frame and bounding box.
4. DO NOT generate CAD code.
5. Respond ONLY with the JSON structure matching the schema.

CONSTRAINTS:
- All dimensions in mm
- Position coordinates relative to origin [0, 0, 0]
- Confidence between 0.0 and 1.0 (1.0 = certain, 0.0 = uncertain)
"""
        
        # Invoke LLM with constrained decoding
        output = self._invoke_llm(prompt, model_tier=ModelTier.PRO)
        
        logger.info(
            f"[{self.name}] Generated geometry with confidence {output.confidence:.2f}"
        )
        return output

    def _build_constraints_prompt(self, brief: DesignBriefStrict) -> str:
        """Build human-readable constraints from strict design brief."""
        lines = [
            f"Part Name: {brief.part_name}",
            f"Type: {brief.part_type}",
            f"Description: {brief.description}",
            "",
            "Material:",
            f"  - Name: {brief.material.name}",
        ]
        
        if brief.material.yield_strength_mpa:
            lines.append(f"  - Yield Strength: {brief.material.yield_strength_mpa} MPa")
        
        lines.extend([
            "",
            "Dimensional Constraints:",
        ])
        
        if brief.dimensions.max_length_mm:
            lines.append(f"  - Max Length: {brief.dimensions.max_length_mm} mm")
        if brief.dimensions.max_width_mm:
            lines.append(f"  - Max Width: {brief.dimensions.max_width_mm} mm")
        if brief.dimensions.max_height_mm:
            lines.append(f"  - Max Height: {brief.dimensions.max_height_mm} mm")
        if brief.dimensions.min_wall_thickness_mm:
            lines.append(f"  - Min Wall Thickness: {brief.dimensions.min_wall_thickness_mm} mm")
        
        if brief.load_requirements:
            lines.append("")
            lines.append("Load Requirements:")
            for load in brief.load_requirements:
                lines.append(f"  - {load.direction.title()}: {load.magnitude_newtons}N (SF={load.safety_factor})")
        
        if brief.geometric_parameters:
            lines.append("")
            lines.append("Key Geometric Parameters:")
            for key, value in brief.geometric_parameters.items():
                lines.append(f"  - {key}: {value}")
        
        if brief.functional_goals:
            lines.append("")
            lines.append("Functional Goals:")
            for goal in brief.functional_goals:
                lines.append(f"  - {goal}")
        
        return "\n".join(lines)


class EvaluatorSkill(BaseSkill[GeometryParametersOutput, JudgeCritiqueOutput]):
    """Evaluator Skill: Judge design against constraints and identify violations.
    
    Input: GeometryParametersOutput (geometry from Designer)
    Output: JudgeCritiqueOutput (violations with spatial specificity)
    
    Uses LLM with constrained decoding to guarantee violations are structured.
    """

    def __init__(self, brief: DesignBriefStrict, max_retries: int = 3):
        super().__init__(name="EvaluatorSkill", max_retries=max_retries)
        self.brief = brief

    def input_schema(self) -> Type[GeometryParametersOutput]:
        return GeometryParametersOutput

    def output_schema(self) -> Type[JudgeCritiqueOutput]:
        return JudgeCritiqueOutput

    def execute(
        self,
        input_data: GeometryParametersOutput,
        image_base64: str | None = None,
        base64_image: str | None = None,
    ) -> JudgeCritiqueOutput:
        """Evaluate geometry against design brief constraints.
        
        Produces structured violations with spatial specificity, NOT prose critique.
        Each violation is actionable and machine-readable.
        """
        
        constraints_text = self._build_constraints_text()
        geometry_text = self._build_geometry_text(input_data)
        
        prompt = f"""You are an expert CAD Vision Judge. Cross-reference the provided 2D snapshot of the generated 3D model with the theoretical GeometryParameters. Identify any missing features, manifold errors, or dimensional anomalies.

Judge the proposed geometry against design constraints.

DESIGN CONSTRAINTS:
{constraints_text}

PROPOSED GEOMETRY:
{geometry_text}

VISUAL REVIEW INSTRUCTIONS:
- Inspect the rendered 2D snapshot of the CAD model alongside the structured geometry.
- Cross-check visible features, silhouette, proportions, and topology against the declared geometry.
- Flag missing holes, incorrect bosses, unexpected protrusions, disconnected bodies, or non-manifold artifacts.

EVALUATION INSTRUCTIONS:
1. Check each constraint against the proposed geometry.
2. For each violation, provide:
   - Type (dimensional_out_of_bounds, stress_limit_exceeded, etc.)
   - Severity (critical, high, medium, low)
   - Description of the specific violation
   - Measured vs. limit value (if applicable)
   - Spatial location [x, y, z] in mm where violation occurs
3. If NO violations found, set overall_pass=true, violations=[].
4. Provide 1-3 actionable recommendations.
5. Rate your confidence (0.0-1.0) in this evaluation.
6. Respond ONLY with JSON matching the schema.

CONSTRAINTS CHECKING:
- All dimensions must be within specified bounds
- All tolerances must be achievable with stated material
- All load cases must satisfy safety factors
"""
        
        # Invoke LLM with constrained decoding
        resolved_image = base64_image or image_base64
        output = self._invoke_llm(
            prompt,
            image_base64=resolved_image,
            model_tier=ModelTier.PRO,
        )
        
        logger.info(
            f"[{self.name}] Evaluation: pass={output.overall_pass}, "
            f"violations={len(output.violations)}, confidence={output.confidence:.2f}"
        )
        return output

    def _build_constraints_text(self) -> str:
        """Build human-readable constraints from design brief."""
        lines = [
            f"Part: {self.brief.part_name} ({self.brief.part_type})",
            f"Description: {self.brief.description}",
            "",
            "Material:",
            f"  {self.brief.material.name}",
        ]
        
        if self.brief.material.yield_strength_mpa:
            lines.append(f"  Yield Strength: {self.brief.material.yield_strength_mpa} MPa")
        
        lines.extend([
            "",
            "Dimensional Bounds:",
        ])
        
        if self.brief.dimensions.max_length_mm:
            lines.append(f"  Max Length: {self.brief.dimensions.max_length_mm} mm")
        if self.brief.dimensions.min_wall_thickness_mm:
            lines.append(f"  Min Wall Thickness: {self.brief.dimensions.min_wall_thickness_mm} mm")
        
        if self.brief.load_requirements:
            lines.append("")
            lines.append("Load Cases:")
            for load in self.brief.load_requirements:
                lines.append(
                    f"  {load.description}: {load.magnitude_newtons}N ({load.direction}), SF={load.safety_factor}"
                )
        
        return "\n".join(lines)

    def _build_geometry_text(self, geometry: GeometryParametersOutput) -> str:
        """Build human-readable geometry description."""
        lines = [
            f"Bounding Box (mm): L={geometry.bounding_box_mm.get('length_mm', 'N/A')}, "
            f"W={geometry.bounding_box_mm.get('width_mm', 'N/A')}, "
            f"H={geometry.bounding_box_mm.get('height_mm', 'N/A')}",
            "",
            "Features:",
        ]

        for i, feature in enumerate(geometry.features, 1):
            lines.append(
                f"  {i}. {feature.feature_type.upper()} at position {feature.position_mm}"
            )
            for param, value in feature.parameters.items():
                lines.append(f"     {param}: {value}")

        if geometry.critical_dimensions:
            lines.append("")
            lines.append("Critical Dimensions:")
            for name, value in geometry.critical_dimensions.items():
                lines.append(f"  {name}: {value} mm")

        return "\n".join(lines)


class ManufacturingInput(BaseModel):
    """Temporary wrapper for manufacturing planning inputs."""

    geometry: GeometryParametersOutput
    machine: MachineConstraints


class ManufacturingSkill(BaseSkill[ManufacturingInput, ToolpathStrategyOutput]):
    """Manufacturing Skill: convert validated geometry to safe toolpath strategy JSON."""

    def __init__(self, max_retries: int = 3):
        super().__init__(name="ManufacturingSkill", max_retries=max_retries)

    def input_schema(self) -> Type[ManufacturingInput]:
        return ManufacturingInput

    def output_schema(self) -> Type[ToolpathStrategyOutput]:
        return ToolpathStrategyOutput

    def execute(
        self,
        input_data: ManufacturingInput,
        image_base64: str | None = None,
    ) -> ToolpathStrategyOutput:
        """Plan deterministic CNC operations constrained by machine limits and tool library."""

        geometry_text = self._build_geometry_text(input_data.geometry)
        machine_text = self._build_machine_constraints_text(input_data.machine)

        prompt = f"""You are an Expert CNC Machinist.

Plan a safe, feasible, and efficient machining strategy for the provided geometry.
Return ONLY JSON matching the required schema.

GEOMETRY:
{geometry_text}

MACHINE CONSTRAINTS:
{machine_text}

MANDATORY RULES:
1. Use ONLY tool IDs that appear in machine.tool_library.
2. Every operation.spindle_rpm must be <= machine.max_rpm.
3. target_depth_mm must be negative (cutting into stock).
4. Use only operation_type values: facing, pocketing, contouring.
5. Prefer conservative feeds/speeds if geometry is ambiguous.
6. Set safety_check_passed=true only if all operations satisfy machine constraints.
"""

        output = self._invoke_llm(
            prompt,
            model_tier=ModelTier.PRO,
        )

        logger.info(
            f"[{self.name}] Planned {len(output.operations)} operations, "
            f"time={output.estimated_machining_time_min:.2f} min, "
            f"safety={output.safety_check_passed}"
        )
        return output

    def _build_geometry_text(self, geometry: GeometryParametersOutput) -> str:
        lines = [
            f"Bounding Box (mm): L={geometry.bounding_box_mm.get('length_mm', 'N/A')}, "
            f"W={geometry.bounding_box_mm.get('width_mm', 'N/A')}, "
            f"H={geometry.bounding_box_mm.get('height_mm', 'N/A')}",
            "",
            "Features:",
        ]

        for idx, feature in enumerate(geometry.features, 1):
            lines.append(f"  {idx}. {feature.feature_type} at {feature.position_mm}")
            for key, value in feature.parameters.items():
                lines.append(f"     - {key}: {value}")

        if geometry.critical_dimensions:
            lines.append("")
            lines.append("Critical Dimensions:")
            for key, value in geometry.critical_dimensions.items():
                lines.append(f"  - {key}: {value} mm")

        return "\n".join(lines)

    def _build_machine_constraints_text(self, machine: MachineConstraints) -> str:
        lines = [
            f"Max RPM: {machine.max_rpm}",
            f"Table X (mm): {machine.table_x_mm}",
            f"Table Y (mm): {machine.table_y_mm}",
            f"Z Clearance (mm): {machine.z_clearance_mm}",
            "Available Tools:",
        ]

        if machine.tool_library:
            for tool in machine.tool_library:
                lines.append(f"  - {tool}")
        else:
            lines.append("  - (none)")

        return "\n".join(lines)
