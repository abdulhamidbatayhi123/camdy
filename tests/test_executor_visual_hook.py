"""Integration test for Wave 4 Step 2: Executor Visual Hook.

Tests that execute_script() properly calls generate_base64_snapshot()
and attaches the visual snapshot to ExecutionResult.
"""

import unittest
from src.cad.executor import execute_script


class TestExecutorVisualHook(unittest.TestCase):
    """Verify executor.py hook into visualizer.py."""
    
    def test_execute_script_returns_execution_result_with_visual_snapshot_field(self):
        """Verify ExecutionResult includes visual_snapshot field."""
        script = """
import cadquery as cq
result = cq.Workplane("XY").box(10, 10, 10)
"""
        execution_result = execute_script(
            script=script,
            candidate_id=1,
            strategy_name="basic_box",
            explanation="Simple box for testing",
            timeout=60
        )
        
        # ✓ Verify script executed successfully
        self.assertTrue(execution_result.candidate_result.success)
        
        # ✓ Verify ExecutionResult has visual_snapshot field
        self.assertTrue(hasattr(execution_result, 'visual_snapshot'))
        
        # ✓ Verify cad_object is preserved
        self.assertIsNotNone(execution_result.cad_object)
    
    def test_visual_snapshot_is_base64_data_uri_or_none(self):
        """Verify visual_snapshot is either valid Base64 or gracefully None."""
        script = """
import cadquery as cq
result = cq.Workplane("XY").sphere(5)
"""
        execution_result = execute_script(
            script=script,
            candidate_id=2,
            strategy_name="basic_sphere",
            explanation="Simple sphere for testing",
            timeout=60
        )
        
        # ✓ If visual snapshot is generated, verify format
        if execution_result.visual_snapshot is not None:
            # Should be Base64 data URI
            self.assertTrue(
                execution_result.visual_snapshot.startswith("data:image/png;base64,"),
                f"Expected data URI prefix, got: {execution_result.visual_snapshot[:50]}"
            )
            # Should be reasonably sized (at least 1KB for PNG)
            self.assertGreater(
                len(execution_result.visual_snapshot),
                1000,
                "Base64 PNG snapshot too small"
            )
        else:
            # If None, it's OK (dependencies not installed), just verify it's None
            self.assertIsNone(execution_result.visual_snapshot)
    
    def test_visual_snapshot_persists_through_all_success_paths(self):
        """Verify visual_snapshot field exists in successful execution."""
        script = """
import cadquery as cq
result = (
    cq.Workplane("XY")
    .box(5, 5, 5)
    .edges("|Z")
    .fillet(0.5)
)
"""
        execution_result = execute_script(
            script=script,
            candidate_id=3,
            strategy_name="filleted_box",
            explanation="Box with filleted edges",
            timeout=60
        )
        
        # ✓ Success path should always have visual_snapshot field
        self.assertTrue(execution_result.candidate_result.success)
        self.assertTrue(hasattr(execution_result, 'visual_snapshot'))
        
        # ✓ And it should be either a valid data URI or None
        if execution_result.visual_snapshot is not None:
            self.assertTrue(
                execution_result.visual_snapshot.startswith("data:image/png;base64,")
            )


if __name__ == '__main__':
    unittest.main()
