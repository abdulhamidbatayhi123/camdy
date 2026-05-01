"""CAD export utilities for CadQuery results.

Exports CadQuery solids to STEP (industry standard), STL (3D printing/vis),
and SVG (2D projection for documentation) formats.
"""

from __future__ import annotations
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def export_step(result: Any, filepath: Path) -> Path:
    """Export a CadQuery result to STEP format.
    
    Args:
        result: CadQuery Workplane or Shape object
        filepath: Output file path (should end with .step or .stp)
        
    Returns:
        Path to the exported file
    """
    import cadquery as cq
    
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)
    
    if isinstance(result, cq.Workplane):
        cq.exporters.export(result, str(filepath), exportType="STEP")
    else:
        cq.exporters.export(result, str(filepath), exportType="STEP")
    
    logger.info(f"[Exporter] STEP exported: {filepath} ({filepath.stat().st_size} bytes)")
    return filepath


def export_stl(result: Any, filepath: Path, tolerance: float = 0.01) -> Path:
    """Export a CadQuery result to STL format.
    
    Args:
        result: CadQuery Workplane or Shape object
        filepath: Output file path (should end with .stl)
        tolerance: Mesh tessellation tolerance (smaller = finer mesh)
        
    Returns:
        Path to the exported file
    """
    import cadquery as cq
    
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)
    
    if isinstance(result, cq.Workplane):
        cq.exporters.export(
            result, str(filepath),
            exportType="STL",
            tolerance=tolerance,
        )
    else:
        cq.exporters.export(result, str(filepath), exportType="STL")
    
    logger.info(f"[Exporter] STL exported: {filepath} ({filepath.stat().st_size} bytes)")
    return filepath


def export_svg(result: Any, filepath: Path) -> Path:
    """Export a CadQuery result to SVG format (2D projection).
    
    Args:
        result: CadQuery Workplane or Shape object
        filepath: Output file path (should end with .svg)
        
    Returns:
        Path to the exported file
    """
    import cadquery as cq
    
    filepath = Path(filepath)
    filepath.parent.mkdir(parents=True, exist_ok=True)
    
    if isinstance(result, cq.Workplane):
        cq.exporters.export(result, str(filepath), exportType="SVG")
    else:
        cq.exporters.export(result, str(filepath), exportType="SVG")
    
    logger.info(f"[Exporter] SVG exported: {filepath}")
    return filepath


def export_all(
    result: Any,
    output_dir: Path,
    filename_base: str = "design",
) -> dict[str, Path]:
    """Export a CadQuery result to all supported formats.
    
    Args:
        result: CadQuery Workplane or Shape object
        output_dir: Directory for output files
        filename_base: Base filename without extension
        
    Returns:
        Dictionary mapping format name to file path
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    
    exports = {}
    
    try:
        exports["step"] = export_step(result, output_dir / f"{filename_base}.step")
    except Exception as e:
        logger.error(f"[Exporter] STEP export failed: {e}")
    
    try:
        exports["stl"] = export_stl(result, output_dir / f"{filename_base}.stl")
    except Exception as e:
        logger.error(f"[Exporter] STL export failed: {e}")
    
    try:
        exports["svg"] = export_svg(result, output_dir / f"{filename_base}.svg")
    except Exception as e:
        logger.error(f"[Exporter] SVG export failed: {e}")
    
    return exports
