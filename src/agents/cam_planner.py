"""CAM Planner Agent — Determines the machining strategy for a given CAD model.

Takes geometry stats from the final CAD model + design brief → produces
a complete MachiningStrategy specifying operations, tools, and cutting parameters.
"""

from __future__ import annotations
import math
import logging

from src.agents.base import BaseAgent
from src.config import get_settings
from src.models.design import DesignBrief
from src.models.evaluation import GeometryStats
from src.models.cam import (
    MachiningStrategy, get_material, MATERIAL_LIBRARY,
    CAMImprovementPlan,
)

logger = logging.getLogger(__name__)

CAM_PLANNER_PROMPT = """You are an expert CNC manufacturing engineer and CAM programmer.

Your task is to create a complete machining strategy for a mechanical part. 
You must specify every operation, tool, and cutting parameter.

## Your Responsibilities:
1. **Analyze the part geometry** — determine which features need machining
2. **Select operations** — choose the right operations in the correct order:
   - `facing` — flatten the stock surface
   - `roughing` — remove bulk material  
   - `pocketing` — clear enclosed areas
   - `contouring` — trace the part outline to final dimensions
   - `drilling` — create holes (through or blind)
   - `finishing` — final surface pass at reduced stepover
   - `chamfering` — break sharp edges

3. **Select tools** — choose appropriate tool for each operation:
   - Face mill (large diameter) for facing
   - End mill for roughing, contouring, pocketing
   - Ball end mill for 3D finishing
   - Drill for holes

4. **Calculate cutting parameters** based on the material:
   - Spindle RPM = (Surface Speed × 1000) / (π × Tool Diameter)
   - Feed Rate = RPM × Flutes × Feed per Tooth
   - Plunge Rate = typically 30-50% of feed rate
   - Depth of Cut and Stepover per material limits

## Operation Sequencing Rules:
1. Facing first (if stock surface is uneven)
2. Roughing before finishing (always)
3. Larger tools before smaller tools
4. Drilling after roughing (chip clearance)
5. Finishing last

## Available Materials and Their Parameters:
{material_table}

## Important Rules:
- Keep spindle speeds within reasonable range (500-10000 RPM)
- Never exceed the material's max depth of cut
- Always include a facing operation if machining from stock
- Include tool changes between operations with different tools
- Tool numbers start at 1 and increment
"""


class CAMPlannerAgent(BaseAgent):
    """CAM Planner Agent: Geometry + Brief → MachiningStrategy.
    
    Uses Gemini Pro for high-quality manufacturing reasoning.
    """

    def __init__(self):
        # Build material table for the prompt
        mat_lines = []
        for m in MATERIAL_LIBRARY.values():
            mat_lines.append(
                f"- {m.display_name}: surface_speed={m.surface_speed} m/min, "
                f"feed_per_tooth={m.feed_per_tooth} mm, "
                f"max_doc={m.max_depth_of_cut} mm, "
                f"max_stepover_ratio={m.max_stepover_ratio}"
            )
        material_table = "\n".join(mat_lines)
        
        super().__init__(
            name="CAM-Planner",
            system_prompt=CAM_PLANNER_PROMPT.format(material_table=material_table),
            use_pro_model=False,
        )

    def plan_machining(
        self,
        brief: DesignBrief,
        geometry_stats: GeometryStats,
        improvement_plan: CAMImprovementPlan | None = None,
    ) -> MachiningStrategy:
        """Create a machining strategy for the given part.
        
        Args:
            brief: Original design brief
            geometry_stats: Geometry stats from the final CAD model
            improvement_plan: Optional improvement from previous CAM iteration
            
        Returns:
            MachiningStrategy with all operations and parameters
        """
        settings = get_settings()
        material_name = brief.material_suggestion or settings.default_material
        material = get_material(material_name)
        
        prompt_parts = [
            f"Create a complete machining strategy for the following part:\n",
            f"PART: {brief.part_name} ({brief.part_type})",
            f"DESCRIPTION: {brief.description}\n",
            f"GEOMETRY:",
            f"  Bounding Box: {geometry_stats.bounding_box_x:.1f} × "
            f"{geometry_stats.bounding_box_y:.1f} × "
            f"{geometry_stats.bounding_box_z:.1f} mm",
        ]
        
        if geometry_stats.volume:
            prompt_parts.append(f"  Volume: {geometry_stats.volume:.1f} mm³")
        
        prompt_parts.extend([
            f"\nMATERIAL: {material.display_name}",
            f"  Surface Speed: {material.surface_speed} m/min",
            f"  Feed per Tooth: {material.feed_per_tooth} mm",
            f"  Max Depth of Cut: {material.max_depth_of_cut} mm",
            f"  Max Stepover: {material.max_stepover_ratio * 100}% of tool diameter",
            f"\nDEFAULT TOOL DIAMETER: {settings.default_tool_diameter} mm",
        ])
        
        # Include key parameters
        prompt_parts.append("\nDESIGN PARAMETERS:")
        for p in brief.geometric_parameters:
            prompt_parts.append(f"  - {p.name}: {p.value} {p.unit}")
        
        # Include improvement plan if iterating
        if improvement_plan:
            prompt_parts.append("\n" + "=" * 50)
            prompt_parts.append("IMPROVEMENTS FROM PREVIOUS CAM ITERATION:")
            for fix in improvement_plan.critical_fixes:
                prompt_parts.append(f"  [CRITICAL] {fix}")
            for change in improvement_plan.parameter_changes:
                prompt_parts.append(f"  [PARAM] {change}")
            for change in improvement_plan.strategy_changes:
                prompt_parts.append(f"  [STRATEGY] {change}")
        
        prompt = "\n".join(prompt_parts)
        
        logger.info(f"[CAM-Planner] Planning machining for {brief.part_name}")
        strategy = self.generate(prompt, MachiningStrategy)
        
        # Ensure material is set
        strategy.material = material_name
        
        logger.info(
            f"[CAM-Planner] Strategy: {len(strategy.operations)} operations, "
            f"{strategy.total_tools} tools"
        )
        return strategy
