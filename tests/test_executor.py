"""Tests for the CadQuery script validator and executor."""

import pytest
from src.cad.validator import validate_script


class TestScriptValidator:
    """Test AST-based script validation."""

    def test_valid_script(self):
        script = """
import cadquery as cq
result = cq.Workplane("XY").box(10, 10, 10)
"""
        result = validate_script(script)
        assert result.is_valid
        assert result.has_result_assignment
        assert len(result.errors) == 0

    def test_missing_result_assignment(self):
        script = """
import cadquery as cq
box = cq.Workplane("XY").box(10, 10, 10)
"""
        result = validate_script(script)
        assert not result.is_valid
        assert any("result" in e.lower() for e in result.errors)

    def test_blocked_import_os(self):
        script = """
import os
import cadquery as cq
result = cq.Workplane("XY").box(10, 10, 10)
"""
        result = validate_script(script)
        assert not result.is_valid
        assert any("os" in e.lower() for e in result.errors)

    def test_blocked_import_subprocess(self):
        script = """
import subprocess
import cadquery as cq
result = cq.Workplane("XY").box(10, 10, 10)
"""
        result = validate_script(script)
        assert not result.is_valid

    def test_blocked_from_import(self):
        script = """
from os import path
import cadquery as cq
result = cq.Workplane("XY").box(10, 10, 10)
"""
        result = validate_script(script)
        assert not result.is_valid

    def test_blocked_eval(self):
        script = """
import cadquery as cq
eval("dangerous")
result = cq.Workplane("XY").box(10, 10, 10)
"""
        result = validate_script(script)
        assert not result.is_valid
        assert any("eval" in e for e in result.errors)

    def test_blocked_exec(self):
        script = """
import cadquery as cq
exec("dangerous")
result = cq.Workplane("XY").box(10, 10, 10)
"""
        result = validate_script(script)
        assert not result.is_valid

    def test_syntax_error(self):
        script = """
import cadquery as cq
result = this is not valid python !!!
"""
        result = validate_script(script)
        assert not result.is_valid
        assert any("syntax" in e.lower() for e in result.errors)

    def test_math_import_allowed(self):
        script = """
import math
import cadquery as cq
radius = math.sqrt(100)
result = cq.Workplane("XY").circle(radius).extrude(10)
"""
        result = validate_script(script)
        assert result.is_valid

    def test_numpy_import_allowed(self):
        script = """
import numpy as np
import cadquery as cq
result = cq.Workplane("XY").box(10, 10, 10)
"""
        result = validate_script(script)
        assert result.is_valid

    def test_missing_cadquery_import_warning(self):
        script = """
result = 42
"""
        result = validate_script(script)
        # Should pass validation but with a warning
        assert result.is_valid  # No errors
        assert any("cadquery" in w.lower() for w in result.warnings)
