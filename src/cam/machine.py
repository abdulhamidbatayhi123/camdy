"""Machine & Tool Library — User's CNC machine profile and tool inventory.

Stores the user's specific machine capabilities, available tools,
and generates constraints for the CAM council to respect.
"""

from __future__ import annotations
import json
import logging
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class CNCTool(BaseModel):
    """A specific cutting tool in the user's inventory."""
    number: int = Field(description="Tool number in the machine magazine")
    tool_type: str = Field(description="'end_mill', 'ball_end', 'face_mill', 'drill', 'reamer', 'tap', 'chamfer_mill'")
    diameter: float = Field(description="Tool diameter in mm")
    flutes: int = Field(default=2, description="Number of flutes/teeth")
    length: float = Field(default=50, description="Overall tool length in mm")
    flute_length: float = Field(default=20, description="Cutting length in mm")
    material: str = Field(default="carbide", description="'carbide', 'hss', 'cobalt', 'ceramic'")
    coating: str = Field(default="none", description="'none', 'TiN', 'TiAlN', 'AlCrN', 'DLC'")
    description: str = Field(default="", description="Human-readable description")
    max_rpm: int = Field(default=10000, description="Max recommended RPM for this tool")
    
    @property
    def radius(self) -> float:
        return self.diameter / 2
    
    def can_cut_depth(self, depth: float) -> bool:
        """Check if this tool is long enough for the required depth."""
        return depth <= self.flute_length


class MachineProfile(BaseModel):
    """A user's CNC machine configuration."""
    name: str = Field(default="Generic 3-Axis Mill", description="Machine name/model")
    machine_type: str = Field(default="3-axis", description="'3-axis', '4-axis', '5-axis', 'lathe', 'mill-turn'")
    controller: str = Field(default="fanuc", description="'fanuc', 'haas', 'siemens', 'heidenhain', 'mach3', 'linuxcnc'")
    
    # Travel limits
    travel_x: float = Field(default=500, description="X-axis travel in mm")
    travel_y: float = Field(default=400, description="Y-axis travel in mm") 
    travel_z: float = Field(default=300, description="Z-axis travel in mm")
    
    # Spindle
    max_rpm: int = Field(default=8000, description="Maximum spindle speed RPM")
    min_rpm: int = Field(default=100, description="Minimum spindle speed RPM")
    spindle_power_kw: float = Field(default=5.5, description="Spindle power in kW")
    
    # Feed rates
    max_feed: float = Field(default=10000, description="Maximum feed rate mm/min")
    max_rapid: float = Field(default=20000, description="Maximum rapid traverse mm/min")
    
    # Tool changer
    tool_capacity: int = Field(default=20, description="Number of tool magazine positions")
    
    # G-code dialect specifics
    gcode_dialect: str = Field(default="standard", description="G-code dialect for post-processing")
    
    def can_fit_part(self, x: float, y: float, z: float) -> bool:
        """Check if a part fits within the machine's travel limits."""
        return x <= self.travel_x and y <= self.travel_y and z <= self.travel_z
    
    def get_dialect_notes(self) -> str:
        """Get G-code dialect-specific notes."""
        dialects = {
            "fanuc": "Standard G-code. G28 for home. M6 for tool change.",
            "haas": "Haas NGC. G28 G91 Z0 for safe home. M6 with Txx.",
            "siemens": "Use CYCLE81 for drilling. G54-G59 work offsets.",
            "heidenhain": "Conversational or ISO. BLK FORM for stock.",
            "mach3": "Standard G-code. No canned cycles on some setups.",
            "linuxcnc": "Standard G-code. O-word subroutines supported.",
        }
        return dialects.get(self.controller, "Standard G-code.")


class ToolLibrary(BaseModel):
    """Complete tool library for a user's machine."""
    tools: list[CNCTool] = Field(default_factory=list)
    
    def get_tool(self, number: int) -> Optional[CNCTool]:
        """Get a tool by number."""
        return next((t for t in self.tools if t.number == number), None)
    
    def find_tools(self, tool_type: str, min_diameter: float = 0, max_diameter: float = 999) -> list[CNCTool]:
        """Find tools matching criteria."""
        return [
            t for t in self.tools 
            if t.tool_type == tool_type 
            and min_diameter <= t.diameter <= max_diameter
        ]
    
    def find_drill_for_hole(self, diameter: float, tolerance: float = 0.1) -> Optional[CNCTool]:
        """Find a drill that matches a hole diameter."""
        drills = self.find_tools("drill")
        for d in drills:
            if abs(d.diameter - diameter) <= tolerance:
                return d
        return None
    
    def best_endmill_for_pocket(self, pocket_width: float) -> Optional[CNCTool]:
        """Find the largest end mill that fits in a pocket."""
        endmills = sorted(
            self.find_tools("end_mill"), 
            key=lambda t: t.diameter, 
            reverse=True
        )
        for em in endmills:
            if em.diameter <= pocket_width * 0.8:  # Tool should be ≤80% of pocket width
                return em
        return endmills[-1] if endmills else None
    
    def summary(self) -> str:
        """Human-readable tool library summary."""
        if not self.tools:
            return "No tools configured. Using default tools."
        lines = []
        for t in sorted(self.tools, key=lambda x: x.number):
            lines.append(f"T{t.number}: {t.tool_type} Ø{t.diameter}mm {t.flutes}F {'(' + t.description + ')' if t.description else ''}")
        return "\n".join(lines)


class UserMachineSetup(BaseModel):
    """Complete machine setup including machine + tools."""
    machine: MachineProfile = Field(default_factory=MachineProfile)
    tool_library: ToolLibrary = Field(default_factory=ToolLibrary)
    
    def save(self, filepath: Path):
        """Save machine setup to JSON."""
        filepath = Path(filepath)
        filepath.parent.mkdir(parents=True, exist_ok=True)
        filepath.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        logger.info(f"[MachineSetup] Saved to {filepath}")
    
    @classmethod
    def load(cls, filepath: Path) -> "UserMachineSetup":
        """Load machine setup from JSON."""
        filepath = Path(filepath)
        if filepath.exists():
            data = json.loads(filepath.read_text(encoding="utf-8"))
            return cls(**data)
        return cls()  # Return defaults if no file
    
    @classmethod
    def default_setup(cls) -> "UserMachineSetup":
        """Create a default machine setup with typical tools."""
        return cls(
            machine=MachineProfile(
                name="Generic 3-Axis CNC Mill",
                machine_type="3-axis",
                controller="fanuc",
                max_rpm=8000,
            ),
            tool_library=ToolLibrary(tools=[
                CNCTool(number=1, tool_type="face_mill", diameter=50, flutes=4,
                        flute_length=5, description="50mm face mill"),
                CNCTool(number=2, tool_type="end_mill", diameter=10, flutes=2,
                        flute_length=25, description="10mm carbide end mill"),
                CNCTool(number=3, tool_type="end_mill", diameter=6, flutes=2,
                        flute_length=20, description="6mm carbide end mill"),
                CNCTool(number=4, tool_type="end_mill", diameter=3, flutes=2,
                        flute_length=12, description="3mm carbide end mill"),
                CNCTool(number=5, tool_type="drill", diameter=8.5, flutes=2,
                        flute_length=40, description="8.5mm HSS drill"),
                CNCTool(number=6, tool_type="drill", diameter=5, flutes=2,
                        flute_length=30, description="5mm HSS drill"),
                CNCTool(number=7, tool_type="drill", diameter=3.3, flutes=2,
                        flute_length=25, description="3.3mm HSS drill (M4 tap)"),
                CNCTool(number=8, tool_type="chamfer_mill", diameter=10, flutes=2,
                        flute_length=8, description="10mm 90° chamfer mill"),
            ]),
        )
    
    def constraints_text(self) -> str:
        """Generate constraint text for the CAM council."""
        m = self.machine
        lines = [
            f"MACHINE: {m.name} ({m.machine_type})",
            f"  Controller: {m.controller}",
            f"  Travel: X={m.travel_x}mm, Y={m.travel_y}mm, Z={m.travel_z}mm",
            f"  Spindle: {m.min_rpm}-{m.max_rpm} RPM, {m.spindle_power_kw}kW",
            f"  Max Feed: {m.max_feed} mm/min",
            f"  Tool Capacity: {m.tool_capacity} positions",
            f"  G-code: {m.get_dialect_notes()}",
            f"",
            f"AVAILABLE TOOLS:",
            self.tool_library.summary(),
            f"",
            f"RULES:",
            f"  - Only use tools listed above. Do NOT invent tools.",
            f"  - Respect the machine's RPM range ({m.min_rpm}-{m.max_rpm}).",
            f"  - Feed rate must not exceed {m.max_feed} mm/min.",
            f"  - Part must fit in the work envelope ({m.travel_x}×{m.travel_y}×{m.travel_z}mm).",
        ]
        return "\n".join(lines)
