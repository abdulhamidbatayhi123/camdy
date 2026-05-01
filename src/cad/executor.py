"""Sandboxed CadQuery script execution engine.

Executes generated Python scripts in an isolated namespace,
extracts the resulting CadQuery solid, and computes geometry statistics.
"""

from __future__ import annotations
import logging
import time
import traceback
import signal
import threading
from typing import Any, Optional

from src.cad.validator import validate_script, ValidationResult
from src.models.evaluation import CandidateResult, GeometryStats
from src.utils.visualizer import generate_base64_snapshot

logger = logging.getLogger(__name__)


class ExecutionResult:
    """Holds CandidateResult metadata, raw CadQuery object, and visual snapshot.
    
    This is the data carrier between Executor (Step 2) and Evaluator (Step 3).
    Includes:
    - candidate_result: Structured metadata (success, error, timing, etc.)
    - cad_object: Raw CadQuery Workplane/Shape (for downstream use)
    - visual_snapshot: Base64-encoded PNG (for multimodal LLM evaluation)
    """
    
    def __init__(
        self,
        candidate_result: CandidateResult,
        cad_object: Any = None,
        visual_snapshot: Optional[str] = None,
    ):
        self.candidate_result = candidate_result
        self.cad_object = cad_object  # The raw CadQuery Workplane/Shape
        self.visual_snapshot = visual_snapshot  # Base64 PNG data URI
    
    @property
    def success(self) -> bool:
        return self.candidate_result.success
    
    @property
    def has_visual(self) -> bool:
        """Check if visual snapshot is available."""
        return self.visual_snapshot is not None and len(self.visual_snapshot) > 0


def execute_script(
    script: str,
    candidate_id: int,
    strategy_name: str,
    explanation: str = "",
    timeout: int = 30,
) -> ExecutionResult:
    """Execute a CadQuery script in a sandboxed namespace.
    
    Args:
        script: Complete CadQuery Python script
        candidate_id: Index of this candidate
        strategy_name: Name of the generation strategy
        explanation: Generator's self-explanation
        timeout: Max execution time in seconds
        
    Returns:
        ExecutionResult with CandidateResult metadata AND the raw CAD object
    """
    # Step 1: Validate before executing
    validation = validate_script(script)
    
    if not validation.is_valid:
        logger.warning(
            f"[Executor] Candidate {candidate_id} failed validation: "
            f"{validation.errors}"
        )
        return ExecutionResult(CandidateResult(
            candidate_id=candidate_id,
            strategy_name=strategy_name,
            success=False,
            error_message=f"Validation failed: {'; '.join(validation.errors)}",
            script=script,
            explanation=explanation,
        ))
    
    if validation.warnings:
        logger.info(
            f"[Executor] Candidate {candidate_id} warnings: {validation.warnings}"
        )
    
    # Step 2: Execute in isolated namespace with timeout
    start_time = time.time()
    namespace: dict[str, Any] = {}
    exec_error: Optional[str] = None
    
    def _run_script():
        nonlocal exec_error
        try:
            exec(script, namespace)
        except Exception as e:
            exec_error = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
    
    thread = threading.Thread(target=_run_script, daemon=True)
    thread.start()
    thread.join(timeout=timeout)
    execution_time = time.time() - start_time
    
    if thread.is_alive():
        logger.warning(
            f"[Executor] Candidate {candidate_id} timed out after {timeout}s"
        )
        return ExecutionResult(CandidateResult(
            candidate_id=candidate_id,
            strategy_name=strategy_name,
            success=False,
            error_message=f"Script execution timed out after {timeout}s",
            execution_time_seconds=execution_time,
            script=script,
            explanation=explanation,
        ))
    
    if exec_error:
        logger.warning(
            f"[Executor] Candidate {candidate_id} execution failed:\n{exec_error}"
        )
        return ExecutionResult(CandidateResult(
            candidate_id=candidate_id,
            strategy_name=strategy_name,
            success=False,
            error_message=exec_error,
            execution_time_seconds=execution_time,
            script=script,
            explanation=explanation,
        ))
    
    # Step 3: Extract the result object
    if "result" not in namespace:
        return ExecutionResult(CandidateResult(
            candidate_id=candidate_id,
            strategy_name=strategy_name,
            success=False,
            error_message="Script executed but no 'result' variable was assigned",
            execution_time_seconds=execution_time,
            script=script,
            explanation=explanation,
        ))
    
    result_obj = namespace["result"]
    
    # Step 4: Extract geometry statistics
    geometry_stats = _extract_geometry_stats(result_obj)
    
    # Step 5: Generate visual snapshot (headless rendering)
    visual_snapshot: Optional[str] = None
    try:
        logger.info(f"[Executor] Candidate {candidate_id}: Generating visual snapshot...")
        visual_snapshot = generate_base64_snapshot(result_obj)
        logger.info(
            f"[Executor] Candidate {candidate_id}: Visual snapshot generated "
            f"({len(visual_snapshot)} chars)"
        )
    except Exception as e:
        logger.warning(
            f"[Executor] Candidate {candidate_id}: Visual snapshot generation failed: {e}. "
            f"Continuing without visual (will degrade multimodal evaluation)."
        )
    
    logger.info(
        f"[Executor] Candidate {candidate_id} SUCCESS in {execution_time:.2f}s"
    )
    
    return ExecutionResult(
        candidate_result=CandidateResult(
            candidate_id=candidate_id,
            strategy_name=strategy_name,
            success=True,
            execution_time_seconds=execution_time,
            script=script,
            explanation=explanation,
            geometry_stats=geometry_stats,
        ),
        cad_object=result_obj,  # Keep the object for export — no re-execution!
        visual_snapshot=visual_snapshot,  # NEW: Base64 PNG for multimodal evaluation
    )


def _extract_geometry_stats(result: Any) -> Optional[GeometryStats]:
    """Extract geometry statistics from a CadQuery result object.
    
    Args:
        result: The CadQuery Workplane or Shape object
        
    Returns:
        GeometryStats or None if extraction fails
    """
    try:
        import cadquery as cq
        
        # Handle different CadQuery result types
        if isinstance(result, cq.Workplane):
            solid = result.val()
        else:
            solid = result
        
        # Get bounding box
        bb = solid.BoundingBox()
        bb_x = bb.xlen
        bb_y = bb.ylen
        bb_z = bb.zlen
        
        # Try to get volume and surface area
        volume = None
        surface_area = None
        is_valid = True
        
        try:
            if hasattr(solid, "Volume"):
                volume = solid.Volume()
            elif hasattr(solid, "wrapped"):
                from OCP.GProp import GProp_GProps
                from OCP.BRepGProp import BRepGProp
                
                props = GProp_GProps()
                BRepGProp.VolumeProperties_s(solid.wrapped, props)
                volume = props.Mass()
                
                surface_props = GProp_GProps()
                BRepGProp.SurfaceProperties_s(solid.wrapped, surface_props)
                surface_area = surface_props.Mass()
        except Exception:
            pass  # Volume/area extraction is optional
        
        return GeometryStats(
            bounding_box_x=round(bb_x, 4),
            bounding_box_y=round(bb_y, 4),
            bounding_box_z=round(bb_z, 4),
            volume=round(volume, 4) if volume else None,
            surface_area=round(surface_area, 4) if surface_area else None,
            is_valid_solid=is_valid,
        )
        
    except Exception as e:
        logger.warning(f"[Executor] Failed to extract geometry stats: {e}")
        return None
