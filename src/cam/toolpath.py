"""Toolpath strategy definitions for basic CNC machining operations.

Defines toolpath strategies (facing, contour, pocket) that convert
geometry bounds and tool parameters into sequences of toolpath moves.
"""

from __future__ import annotations
import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class MoveType(Enum):
    """Type of CNC machine move."""
    RAPID = "G0"      # Rapid positioning (no cutting)
    LINEAR = "G1"     # Linear interpolation (cutting)
    CW_ARC = "G2"     # Clockwise arc
    CCW_ARC = "G3"    # Counter-clockwise arc


@dataclass
class ToolMove:
    """A single toolpath move."""
    move_type: MoveType
    x: Optional[float] = None
    y: Optional[float] = None
    z: Optional[float] = None
    feed_rate: Optional[float] = None  # mm/min
    i: Optional[float] = None  # Arc center offset X (for G2/G3)
    j: Optional[float] = None  # Arc center offset Y (for G2/G3)


@dataclass
class ToolParameters:
    """CNC tool configuration."""
    tool_number: int = 1
    tool_diameter: float = 6.0      # mm
    spindle_speed: int = 3000       # RPM
    feed_rate: float = 500.0        # mm/min (cutting feed)
    plunge_rate: float = 200.0      # mm/min (Z plunge feed)
    depth_of_cut: float = 1.0       # mm per pass
    stepover: float = 0.6           # Fraction of tool diameter for lateral step
    safe_z: float = 5.0             # Safe retract height above workpiece
    coolant: bool = True


@dataclass
class WorkpieceBounds:
    """Bounding box of the workpiece to machine."""
    x_min: float = 0.0
    x_max: float = 50.0
    y_min: float = 0.0
    y_max: float = 50.0
    z_top: float = 0.0       # Top of stock
    z_bottom: float = -10.0  # Final depth


class FacingStrategy:
    """Surface facing operation — flattens the top of a workpiece.
    
    Creates a zigzag pattern across the surface, taking multiple
    passes at increasing depth until the target depth is reached.
    """
    
    def __init__(self, tool: ToolParameters, bounds: WorkpieceBounds):
        self.tool = tool
        self.bounds = bounds
    
    def generate_moves(self, target_z: float = -1.0) -> list[ToolMove]:
        """Generate facing toolpath moves.
        
        Args:
            target_z: Target Z depth for facing
            
        Returns:
            List of ToolMove objects
        """
        moves: list[ToolMove] = []
        step = self.tool.tool_diameter * self.tool.stepover
        doc = self.tool.depth_of_cut
        
        # Calculate number of Z passes
        total_depth = self.bounds.z_top - target_z
        num_z_passes = max(1, math.ceil(total_depth / doc))
        
        for z_pass in range(num_z_passes):
            current_z = self.bounds.z_top - (z_pass + 1) * doc
            current_z = max(current_z, target_z)
            
            # Generate zigzag pattern
            y = self.bounds.y_min - self.tool.tool_diameter / 2
            direction = 1  # 1 = left-to-right, -1 = right-to-left
            
            while y <= self.bounds.y_max + self.tool.tool_diameter / 2:
                if direction == 1:
                    x_start = self.bounds.x_min - self.tool.tool_diameter / 2
                    x_end = self.bounds.x_max + self.tool.tool_diameter / 2
                else:
                    x_start = self.bounds.x_max + self.tool.tool_diameter / 2
                    x_end = self.bounds.x_min - self.tool.tool_diameter / 2
                
                # Rapid to start position
                moves.append(ToolMove(MoveType.RAPID, z=self.tool.safe_z))
                moves.append(ToolMove(MoveType.RAPID, x=x_start, y=y))
                
                # Plunge to cutting depth
                moves.append(ToolMove(MoveType.LINEAR, z=current_z, feed_rate=self.tool.plunge_rate))
                
                # Cut across
                moves.append(ToolMove(MoveType.LINEAR, x=x_end, feed_rate=self.tool.feed_rate))
                
                y += step
                direction *= -1
        
        # Retract
        moves.append(ToolMove(MoveType.RAPID, z=self.tool.safe_z))
        return moves


class ContourStrategy:
    """Profile contour milling — traces the outline of a part.
    
    Creates 2D contour passes at progressive depths around
    the perimeter of the workpiece bounds.
    """
    
    def __init__(self, tool: ToolParameters, bounds: WorkpieceBounds):
        self.tool = tool
        self.bounds = bounds
    
    def generate_moves(self) -> list[ToolMove]:
        """Generate contour toolpath moves around the rectangular boundary."""
        moves: list[ToolMove] = []
        doc = self.tool.depth_of_cut
        offset = self.tool.tool_diameter / 2  # Tool radius offset
        
        total_depth = self.bounds.z_top - self.bounds.z_bottom
        num_passes = max(1, math.ceil(total_depth / doc))
        
        # Contour corners (offset inward by tool radius)
        x1 = self.bounds.x_min + offset
        y1 = self.bounds.y_min + offset
        x2 = self.bounds.x_max - offset
        y2 = self.bounds.y_max - offset
        
        for z_pass in range(num_passes):
            current_z = self.bounds.z_top - (z_pass + 1) * doc
            current_z = max(current_z, self.bounds.z_bottom)
            
            # Rapid to start
            moves.append(ToolMove(MoveType.RAPID, z=self.tool.safe_z))
            moves.append(ToolMove(MoveType.RAPID, x=x1, y=y1))
            
            # Plunge
            moves.append(ToolMove(MoveType.LINEAR, z=current_z, feed_rate=self.tool.plunge_rate))
            
            # Traverse the rectangle (CW)
            moves.append(ToolMove(MoveType.LINEAR, x=x2, y=y1, feed_rate=self.tool.feed_rate))
            moves.append(ToolMove(MoveType.LINEAR, x=x2, y=y2, feed_rate=self.tool.feed_rate))
            moves.append(ToolMove(MoveType.LINEAR, x=x1, y=y2, feed_rate=self.tool.feed_rate))
            moves.append(ToolMove(MoveType.LINEAR, x=x1, y=y1, feed_rate=self.tool.feed_rate))
        
        # Retract
        moves.append(ToolMove(MoveType.RAPID, z=self.tool.safe_z))
        return moves


class PocketStrategy:
    """Pocket clearing — removes material from an enclosed area.
    
    Uses a zigzag pattern at progressive depths to clear a rectangular pocket.
    """
    
    def __init__(self, tool: ToolParameters, bounds: WorkpieceBounds):
        self.tool = tool
        self.bounds = bounds
    
    def generate_moves(self) -> list[ToolMove]:
        """Generate pocket clearing toolpath moves."""
        moves: list[ToolMove] = []
        step = self.tool.tool_diameter * self.tool.stepover
        doc = self.tool.depth_of_cut
        offset = self.tool.tool_diameter / 2
        
        total_depth = self.bounds.z_top - self.bounds.z_bottom
        num_z_passes = max(1, math.ceil(total_depth / doc))
        
        for z_pass in range(num_z_passes):
            current_z = self.bounds.z_top - (z_pass + 1) * doc
            current_z = max(current_z, self.bounds.z_bottom)
            
            # Zigzag within pocket bounds
            y = self.bounds.y_min + offset
            direction = 1
            
            first_move = True
            while y <= self.bounds.y_max - offset:
                if direction == 1:
                    x_start = self.bounds.x_min + offset
                    x_end = self.bounds.x_max - offset
                else:
                    x_start = self.bounds.x_max - offset
                    x_end = self.bounds.x_min + offset
                
                if first_move:
                    moves.append(ToolMove(MoveType.RAPID, z=self.tool.safe_z))
                    moves.append(ToolMove(MoveType.RAPID, x=x_start, y=y))
                    moves.append(ToolMove(
                        MoveType.LINEAR, z=current_z, feed_rate=self.tool.plunge_rate
                    ))
                    first_move = False
                else:
                    # Step over
                    moves.append(ToolMove(
                        MoveType.LINEAR, x=x_start, y=y, feed_rate=self.tool.feed_rate
                    ))
                
                # Cut across
                moves.append(ToolMove(
                    MoveType.LINEAR, x=x_end, feed_rate=self.tool.feed_rate
                ))
                
                y += step
                direction *= -1
        
        # Retract
        moves.append(ToolMove(MoveType.RAPID, z=self.tool.safe_z))
        return moves
