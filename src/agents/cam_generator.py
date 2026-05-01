"""CAM Generator Agent — Produces G-code from a machining strategy.

Takes a MachiningStrategy + geometry bounds → generates G-code by selecting
and configuring the appropriate toolpath strategies for each operation.
"""

from __future__ import annotations
import logging
import math
from typing import Optional

from src.agents.base import BaseAgent
from src.cam.toolpath import (
    ToolParameters, WorkpieceBounds, ToolMove, MoveType,
    FacingStrategy, ContourStrategy, PocketStrategy,
)
from src.cam.gcode import GCodeGenerator, validate_gcode
from src.models.evaluation import GeometryStats
from src.models.cam import (
    MachiningStrategy, MachiningOperation,
    CAMImprovementPlan, get_material,
)

logger = logging.getLogger(__name__)


class CAMGeneratorAgent:
    """CAM Generator: MachiningStrategy + geometry → G-code.
    
    This is a deterministic agent (no LLM) that converts the
    CAM Planner's strategy into actual G-code using the toolpath engine.
    """
    
    def generate_gcode(
        self,
        strategy: MachiningStrategy,
        geometry_stats: GeometryStats,
        part_name: str = "CAD-CAM-Part",
        improvement_plan: Optional[CAMImprovementPlan] = None,
    ) -> str:
        """Generate G-code from a machining strategy.
        
        Args:
            strategy: Machining strategy from CAM Planner
            geometry_stats: Geometry bounds of the part
            part_name: Name for the G-code program header
            improvement_plan: Optional corrections from previous iteration
            
        Returns:
            Complete G-code program string
        """
        all_gcode_sections: list[str] = []
        
        # Set up workpiece bounds
        bounds = WorkpieceBounds(
            x_min=0,
            x_max=geometry_stats.bounding_box_x,
            y_min=0,
            y_max=geometry_stats.bounding_box_y,
            z_top=0,
            z_bottom=-geometry_stats.bounding_box_z,
        )
        
        # Process each operation
        all_moves: list[ToolMove] = []
        current_tool: int = -1
        
        for op in strategy.operations:
            # Tool change if needed
            if op.tool.tool_number != current_tool:
                current_tool = op.tool.tool_number
                # Add tool change comment (actual M6 handled by GCodeGenerator preamble)
            
            # Build tool parameters from the operation
            tool = ToolParameters(
                tool_number=op.tool.tool_number,
                tool_diameter=op.tool.diameter,
                spindle_speed=op.spindle_speed,
                feed_rate=op.feed_rate,
                plunge_rate=op.plunge_rate,
                depth_of_cut=op.depth_of_cut,
                stepover=op.stepover / op.tool.diameter if op.tool.diameter > 0 else 0.5,
                safe_z=5.0,
                coolant=True,
            )
            
            # Generate toolpath moves based on operation type
            target_z = op.target_z if op.target_z is not None else bounds.z_bottom
            
            moves = self._generate_operation_moves(
                op_type=op.operation_type,
                tool=tool,
                bounds=bounds,
                target_z=target_z,
            )
            
            all_moves.extend(moves)
        
        # If no operations produced moves, generate a basic facing + contour
        if not all_moves:
            logger.warning("[CAM-Generator] No moves from strategy, using fallback")
            tool = ToolParameters()
            facing = FacingStrategy(tool, bounds)
            contour = ContourStrategy(tool, bounds)
            all_moves = facing.generate_moves(-1.0) + contour.generate_moves()
        
        # Generate G-code from all the moves
        # Use the first operation's tool for the preamble
        if strategy.operations:
            first_op = strategy.operations[0]
            primary_tool = ToolParameters(
                tool_number=first_op.tool.tool_number,
                tool_diameter=first_op.tool.diameter,
                spindle_speed=first_op.spindle_speed,
                feed_rate=first_op.feed_rate,
                plunge_rate=first_op.plunge_rate,
                depth_of_cut=first_op.depth_of_cut,
            )
        else:
            primary_tool = ToolParameters()
        
        generator = GCodeGenerator(primary_tool)
        gcode = generator.generate(all_moves, part_name=part_name)
        
        logger.info(
            f"[CAM-Generator] Generated {len(gcode)} chars, "
            f"{len(all_moves)} moves from {len(strategy.operations)} operations"
        )
        
        return gcode
    
    def _generate_operation_moves(
        self,
        op_type: str,
        tool: ToolParameters,
        bounds: WorkpieceBounds,
        target_z: float,
    ) -> list[ToolMove]:
        """Generate moves for a single machining operation.
        
        Args:
            op_type: Operation type string
            tool: Configured tool parameters
            bounds: Workpiece bounds
            target_z: Target Z depth for this operation
            
        Returns:
            List of ToolMove objects
        """
        op_lower = op_type.lower()
        
        if op_lower in ("facing", "face"):
            strategy = FacingStrategy(tool, bounds)
            return strategy.generate_moves(target_z=max(target_z, -3.0))
        
        elif op_lower in ("roughing", "rough"):
            # Roughing = pocket clearing with larger stepover
            strategy = PocketStrategy(tool, bounds)
            return strategy.generate_moves()
        
        elif op_lower in ("pocketing", "pocket"):
            strategy = PocketStrategy(tool, bounds)
            return strategy.generate_moves()
        
        elif op_lower in ("contouring", "contour", "finishing", "finish"):
            strategy = ContourStrategy(tool, bounds)
            return strategy.generate_moves()
        
        elif op_lower in ("drilling", "drill"):
            # Simple drilling: plunge at center points
            moves = []
            # Drill at the center of the workpiece as a default
            cx = (bounds.x_min + bounds.x_max) / 2
            cy = (bounds.y_min + bounds.y_max) / 2
            
            moves.append(ToolMove(MoveType.RAPID, z=tool.safe_z))
            moves.append(ToolMove(MoveType.RAPID, x=cx, y=cy))
            moves.append(ToolMove(MoveType.LINEAR, z=target_z, feed_rate=tool.plunge_rate))
            moves.append(ToolMove(MoveType.RAPID, z=tool.safe_z))
            return moves
        
        elif op_lower in ("chamfering", "chamfer"):
            # Simple chamfer pass at the contour with reduced depth
            chamfer_bounds = WorkpieceBounds(
                x_min=bounds.x_min,
                x_max=bounds.x_max,
                y_min=bounds.y_min,
                y_max=bounds.y_max,
                z_top=0,
                z_bottom=-0.5,  # Shallow chamfer
            )
            strategy = ContourStrategy(tool, chamfer_bounds)
            return strategy.generate_moves()
        
        else:
            logger.warning(f"[CAM-Generator] Unknown operation type: {op_type}")
            return []
