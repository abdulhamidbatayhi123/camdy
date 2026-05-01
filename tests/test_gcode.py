"""Tests for G-code generation and validation."""

import pytest
from src.cam.toolpath import (
    ToolParameters, WorkpieceBounds, ToolMove, MoveType,
    FacingStrategy, ContourStrategy, PocketStrategy,
)
from src.cam.gcode import GCodeGenerator, validate_gcode


class TestToolpath:
    """Test toolpath strategy generation."""

    def test_facing_strategy_generates_moves(self):
        tool = ToolParameters()
        bounds = WorkpieceBounds(x_min=0, x_max=50, y_min=0, y_max=50, z_top=0, z_bottom=-10)
        strategy = FacingStrategy(tool, bounds)
        moves = strategy.generate_moves(target_z=-1.0)
        
        assert len(moves) > 0
        # Should end with a rapid retract
        assert moves[-1].move_type == MoveType.RAPID
        assert moves[-1].z == tool.safe_z

    def test_contour_strategy_generates_moves(self):
        tool = ToolParameters()
        bounds = WorkpieceBounds(x_min=0, x_max=50, y_min=0, y_max=50, z_top=0, z_bottom=-5)
        strategy = ContourStrategy(tool, bounds)
        moves = strategy.generate_moves()
        
        assert len(moves) > 0
        # Should have linear cutting moves
        linear_moves = [m for m in moves if m.move_type == MoveType.LINEAR]
        assert len(linear_moves) > 0

    def test_pocket_strategy_generates_moves(self):
        tool = ToolParameters()
        bounds = WorkpieceBounds(x_min=0, x_max=30, y_min=0, y_max=30, z_top=0, z_bottom=-5)
        strategy = PocketStrategy(tool, bounds)
        moves = strategy.generate_moves()
        
        assert len(moves) > 0


class TestGCodeGeneration:
    """Test G-code generation and validation."""

    def test_basic_gcode_generation(self):
        tool = ToolParameters(tool_number=1, spindle_speed=3000)
        moves = [
            ToolMove(MoveType.RAPID, z=5.0),
            ToolMove(MoveType.RAPID, x=0, y=0),
            ToolMove(MoveType.LINEAR, z=-1.0, feed_rate=200),
            ToolMove(MoveType.LINEAR, x=50.0, feed_rate=500),
            ToolMove(MoveType.RAPID, z=5.0),
        ]
        
        generator = GCodeGenerator(tool)
        gcode = generator.generate(moves, part_name="Test Part")
        
        assert "%" in gcode
        assert "M3" in gcode or "M03" in gcode  # Spindle start
        assert "M30" in gcode  # Program end
        assert "G21" in gcode  # Metric mode
        assert "Test Part" in gcode

    def test_gcode_validation_valid(self):
        tool = ToolParameters()
        bounds = WorkpieceBounds()
        facing = FacingStrategy(tool, bounds)
        moves = facing.generate_moves(target_z=-1.0)
        
        generator = GCodeGenerator(tool)
        gcode = generator.generate(moves)
        
        is_valid, issues = validate_gcode(gcode)
        assert is_valid, f"Validation issues: {issues}"

    def test_gcode_validation_invalid(self):
        # Empty program
        is_valid, issues = validate_gcode("")
        assert not is_valid
        assert len(issues) > 0

    def test_gcode_has_preamble(self):
        tool = ToolParameters(tool_number=2, spindle_speed=5000, coolant=True)
        moves = [ToolMove(MoveType.LINEAR, x=10, feed_rate=500)]
        
        generator = GCodeGenerator(tool)
        gcode = generator.generate(moves)
        
        assert "T2" in gcode  # Tool number
        assert "S5000" in gcode  # Spindle speed
        assert "M8" in gcode  # Coolant on

    def test_facing_contour_full_pipeline(self):
        """Integration test: toolpath → gcode → validation."""
        tool = ToolParameters(
            tool_diameter=6.0,
            spindle_speed=3000,
            feed_rate=500,
            depth_of_cut=1.0,
        )
        bounds = WorkpieceBounds(
            x_min=0, x_max=40,
            y_min=0, y_max=40,
            z_top=0, z_bottom=-5,
        )
        
        # Generate toolpaths
        facing = FacingStrategy(tool, bounds)
        contour = ContourStrategy(tool, bounds)
        all_moves = facing.generate_moves(-1) + contour.generate_moves()
        
        # Generate G-code
        gen = GCodeGenerator(tool, program_number=2000)
        gcode = gen.generate(all_moves, "Spur Gear Blank")
        
        # Validate
        is_valid, issues = validate_gcode(gcode)
        assert is_valid, f"Issues: {issues}"
        assert len(gcode) > 100  # Should be a substantial program
