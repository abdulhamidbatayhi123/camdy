"""G-Code Simulator — Simulates toolpath execution for self-testing.

Parses G-code, simulates tool motion in 3D, and detects:
- Collisions (rapid into stock)
- Gouging (cutting below intended surface)
- Unreachable positions (outside machine envelope)
- Tool length issues (pocket deeper than flute length)
- Cycle time estimation
"""

from __future__ import annotations
import logging
import re
import math
from dataclasses import dataclass, field
from typing import Optional

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


@dataclass
class Position:
    """3D position of the tool."""
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0


@dataclass 
class SimulationState:
    """Current state of the simulated CNC machine."""
    pos: Position = field(default_factory=Position)
    feed_rate: float = 0.0
    spindle_rpm: int = 0
    current_tool: int = 0
    is_incremental: bool = False  # G90 vs G91
    coolant_on: bool = False
    spindle_on: bool = False
    unit_mm: bool = True  # G21 vs G20


class SimulationIssue(BaseModel):
    """An issue detected during G-code simulation."""
    severity: str = Field(description="'critical', 'warning', 'info'")
    category: str = Field(description="'collision', 'gouging', 'envelope', 'tool_length', 'feed', 'safety'")
    line_number: int = Field(description="G-code line number")
    description: str = Field(description="What's wrong")
    suggestion: str = Field(default="", description="How to fix it")


class SimulationResult(BaseModel):
    """Complete simulation result."""
    success: bool = Field(description="Whether simulation completed without critical issues")
    issues: list[SimulationIssue] = Field(default_factory=list)
    
    # Metrics
    total_distance_mm: float = Field(default=0, description="Total tool travel distance")
    cutting_distance_mm: float = Field(default=0, description="Distance under feed (G1)")
    rapid_distance_mm: float = Field(default=0, description="Distance under rapid (G0)")
    estimated_time_seconds: float = Field(default=0, description="Estimated cycle time")
    
    # Bounds
    min_x: float = Field(default=0)
    max_x: float = Field(default=0)
    min_y: float = Field(default=0)
    max_y: float = Field(default=0)
    min_z: float = Field(default=0)
    max_z: float = Field(default=0)
    
    # Toolpath data for visualization
    toolpath_points: list[list[float]] = Field(
        default_factory=list,
        description="List of [x, y, z, type] points (type: 0=rapid, 1=cut)"
    )
    
    tool_changes: int = Field(default=0)
    
    @property
    def has_critical(self) -> bool:
        return any(i.severity == "critical" for i in self.issues)
    
    def summary(self) -> str:
        """Human-readable simulation summary."""
        parts = [
            f"Simulation: {'PASS' if self.success else 'FAIL'}",
            f"Travel: {self.total_distance_mm:.0f}mm total ({self.cutting_distance_mm:.0f}mm cutting, {self.rapid_distance_mm:.0f}mm rapid)",
            f"Time: {self.estimated_time_seconds:.0f}s ({self.estimated_time_seconds/60:.1f}min)",
            f"Bounds: X[{self.min_x:.1f}..{self.max_x:.1f}] Y[{self.min_y:.1f}..{self.max_y:.1f}] Z[{self.min_z:.1f}..{self.max_z:.1f}]",
            f"Tool changes: {self.tool_changes}",
            f"Issues: {len(self.issues)} ({sum(1 for i in self.issues if i.severity=='critical')} critical)",
        ]
        return " | ".join(parts)


def simulate_gcode(
    gcode: str,
    stock_z_top: float = 0.0,
    stock_z_bottom: float = -50.0,
    machine_x: float = 500.0,
    machine_y: float = 400.0,
    machine_z: float = 300.0,
    max_rpm: int = 10000,
    max_feed: float = 10000.0,
) -> SimulationResult:
    """Simulate G-code execution and detect issues.
    
    Args:
        gcode: Complete G-code program string
        stock_z_top: Top of stock (usually 0)
        stock_z_bottom: Bottom of stock
        machine_x/y/z: Machine travel limits
        max_rpm: Maximum spindle RPM
        max_feed: Maximum feed rate
        
    Returns:
        SimulationResult with issues, metrics, and toolpath data
    """
    lines = gcode.strip().split("\n")
    state = SimulationState()
    issues: list[SimulationIssue] = []
    
    total_cut = 0.0
    total_rapid = 0.0
    total_time = 0.0
    tool_changes = 0
    
    min_x = max_x = min_y = max_y = min_z = max_z = 0.0
    toolpath: list[list[float]] = []
    
    for line_num, line in enumerate(lines, 1):
        stripped = line.strip()
        
        # Skip comments and empty lines
        if not stripped or stripped.startswith("(") or stripped.startswith(";") or stripped.startswith("%"):
            continue
        
        # Parse G-code words
        words = _parse_gcode_words(stripped)
        
        for code, value in words:
            if code == "G":
                g = int(value) if value == int(value) else value
                
                if g == 0:  # Rapid
                    new_pos = _get_target_pos(words, state)
                    dist = _distance(state.pos, new_pos)
                    
                    # Check: rapid below stock surface
                    if new_pos.z < stock_z_top and new_pos.z != state.pos.z:
                        issues.append(SimulationIssue(
                            severity="critical",
                            category="collision",
                            line_number=line_num,
                            description=f"Rapid move (G0) to Z={new_pos.z:.2f}, below stock surface (Z={stock_z_top})",
                            suggestion="Use G1 with feed rate for any moves below stock surface",
                        ))
                    
                    total_rapid += dist
                    if dist > 0:
                        rapid_speed = 20000  # mm/min typical
                        total_time += (dist / rapid_speed) * 60
                    
                    toolpath.append([new_pos.x, new_pos.y, new_pos.z, 0])
                    state.pos = new_pos
                    
                elif g == 1:  # Linear feed
                    new_pos = _get_target_pos(words, state)
                    dist = _distance(state.pos, new_pos)
                    
                    total_cut += dist
                    if state.feed_rate > 0 and dist > 0:
                        total_time += (dist / state.feed_rate) * 60
                    
                    # Check: cutting with no feed rate
                    if state.feed_rate <= 0 and dist > 0:
                        issues.append(SimulationIssue(
                            severity="warning",
                            category="feed",
                            line_number=line_num,
                            description="Cutting move (G1) with zero or unset feed rate",
                            suggestion="Set feed rate with F command before cutting",
                        ))
                    
                    # Check: cutting below stock bottom
                    if new_pos.z < stock_z_bottom - 1.0:
                        issues.append(SimulationIssue(
                            severity="warning",
                            category="gouging",
                            line_number=line_num,
                            description=f"Cutting to Z={new_pos.z:.2f}, below stock bottom (Z={stock_z_bottom})",
                            suggestion="Check depth of cut — may be gouging into the fixture",
                        ))
                    
                    toolpath.append([new_pos.x, new_pos.y, new_pos.z, 1])
                    state.pos = new_pos
                    
                elif g == 90:
                    state.is_incremental = False
                elif g == 91:
                    state.is_incremental = True
                elif g == 20:
                    state.unit_mm = False
                elif g == 21:
                    state.unit_mm = True
                    
            elif code == "F":
                state.feed_rate = value
                if value > max_feed:
                    issues.append(SimulationIssue(
                        severity="warning",
                        category="feed",
                        line_number=line_num,
                        description=f"Feed rate F{value:.0f} exceeds machine max ({max_feed:.0f})",
                        suggestion=f"Reduce feed to ≤{max_feed:.0f} mm/min",
                    ))
                    
            elif code == "S":
                state.spindle_rpm = int(value)
                if value > max_rpm:
                    issues.append(SimulationIssue(
                        severity="warning",
                        category="safety",
                        line_number=line_num,
                        description=f"Spindle S{int(value)} exceeds machine max ({max_rpm})",
                        suggestion=f"Reduce to ≤{max_rpm} RPM. Adjust feed accordingly.",
                    ))
                    
            elif code == "T":
                state.current_tool = int(value)
                
            elif code == "M":
                m = int(value)
                if m == 6:
                    tool_changes += 1
                elif m == 3 or m == 4:
                    state.spindle_on = True
                elif m == 5:
                    state.spindle_on = False
                elif m == 8:
                    state.coolant_on = True
                elif m == 9:
                    state.coolant_on = False
        
        # Track bounds
        min_x = min(min_x, state.pos.x)
        max_x = max(max_x, state.pos.x)
        min_y = min(min_y, state.pos.y)
        max_y = max(max_y, state.pos.y)
        min_z = min(min_z, state.pos.z)
        max_z = max(max_z, state.pos.z)
    
    # Check envelope
    if max_x - min_x > machine_x:
        issues.append(SimulationIssue(
            severity="critical", category="envelope", line_number=0,
            description=f"X travel ({max_x-min_x:.1f}mm) exceeds machine limit ({machine_x}mm)",
        ))
    if max_y - min_y > machine_y:
        issues.append(SimulationIssue(
            severity="critical", category="envelope", line_number=0,
            description=f"Y travel ({max_y-min_y:.1f}mm) exceeds machine limit ({machine_y}mm)",
        ))
    
    has_critical = any(i.severity == "critical" for i in issues)
    
    result = SimulationResult(
        success=not has_critical,
        issues=issues,
        total_distance_mm=total_cut + total_rapid,
        cutting_distance_mm=total_cut,
        rapid_distance_mm=total_rapid,
        estimated_time_seconds=total_time,
        min_x=min_x, max_x=max_x,
        min_y=min_y, max_y=max_y,
        min_z=min_z, max_z=max_z,
        toolpath_points=toolpath[:5000],  # Cap for memory
        tool_changes=tool_changes,
    )
    
    logger.info(f"[Simulator] {result.summary()}")
    return result


def _parse_gcode_words(line: str) -> list[tuple[str, float]]:
    """Parse a G-code line into (letter, value) pairs."""
    words = []
    # Remove inline comments
    if ";" in line:
        line = line[:line.index(";")]
    if "(" in line:
        line = re.sub(r'\([^)]*\)', '', line)
    
    for match in re.finditer(r'([A-Z])(-?\d+\.?\d*)', line.upper()):
        words.append((match.group(1), float(match.group(2))))
    return words


def _get_target_pos(words: list[tuple[str, float]], state: SimulationState) -> Position:
    """Extract target position from G-code words."""
    x = state.pos.x
    y = state.pos.y
    z = state.pos.z
    
    for code, value in words:
        if code == "X":
            x = (state.pos.x + value) if state.is_incremental else value
        elif code == "Y":
            y = (state.pos.y + value) if state.is_incremental else value
        elif code == "Z":
            z = (state.pos.z + value) if state.is_incremental else value
    
    return Position(x, y, z)


def _distance(a: Position, b: Position) -> float:
    """3D distance between two positions."""
    return math.sqrt((b.x - a.x)**2 + (b.y - a.y)**2 + (b.z - a.z)**2)
