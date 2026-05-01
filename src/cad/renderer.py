"""Offscreen CAD model renderer for visual evaluation.

Renders CadQuery solids to PNG images so the Evaluator agent can
visually verify geometry using Gemini Vision.
"""

from __future__ import annotations
import base64
import logging
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)


def render_to_png(cad_object: Any, output_path: Path, width: int = 800, height: int = 600) -> Optional[Path]:
    """Render a CadQuery solid to a PNG image for visual evaluation.
    
    Uses CadQuery's SVG exporter as a reliable cross-platform approach,
    then converts to PNG via embedded rendering if available.
    Falls back to SVG if PNG conversion not available.
    
    Args:
        cad_object: CadQuery Workplane or Shape object
        output_path: Path to save the rendered image
        width: Image width in pixels
        height: Image height in pixels
        
    Returns:
        Path to the rendered image, or None if rendering failed
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    try:
        import cadquery as cq
        
        # Export multi-view SVG (top, front, isometric)
        svg_path = output_path.with_suffix('.svg')
        
        if isinstance(cad_object, cq.Workplane):
            # Export SVG with isometric projection
            svg_content = cq.exporters.export(
                cad_object, str(svg_path), exportType="SVG",
            )
        
        # Try to convert SVG to PNG using cairosvg if available
        try:
            import cairosvg
            png_path = output_path.with_suffix('.png')
            cairosvg.svg2png(
                url=str(svg_path),
                write_to=str(png_path),
                output_width=width,
                output_height=height,
            )
            logger.info(f"[Renderer] PNG rendered: {png_path}")
            return png_path
        except ImportError:
            # cairosvg not available, use SVG directly
            logger.info(f"[Renderer] SVG rendered (no cairosvg): {svg_path}")
            return svg_path
            
    except Exception as e:
        logger.warning(f"[Renderer] Rendering failed: {e}")
        return None


def render_to_base64(cad_object: Any, width: int = 800, height: int = 600) -> Optional[str]:
    """Render a CadQuery solid and return as base64-encoded image data.
    
    Args:
        cad_object: CadQuery Workplane or Shape object  
        width: Image width
        height: Image height
        
    Returns:
        Base64-encoded image string, or None if rendering failed
    """
    try:
        import cadquery as cq
        import io
        
        if isinstance(cad_object, cq.Workplane):
            # Use SVG export to string
            svg_str = cq.exporters.getSVG(cad_object)
            
            # Try PNG conversion
            try:
                import cairosvg
                png_bytes = cairosvg.svg2png(
                    bytestring=svg_str.encode('utf-8'),
                    output_width=width,
                    output_height=height,
                )
                b64 = base64.b64encode(png_bytes).decode('utf-8')
                return f"data:image/png;base64,{b64}"
            except ImportError:
                # Return SVG as base64 instead
                b64 = base64.b64encode(svg_str.encode('utf-8')).decode('utf-8')
                return f"data:image/svg+xml;base64,{b64}"
                
    except Exception as e:
        logger.warning(f"[Renderer] Base64 rendering failed: {e}")
        return None


def render_multi_view(cad_object: Any, output_dir: Path, name: str = "preview") -> list[Path]:
    """Render multiple views of a CAD model (front, top, isometric).
    
    Args:
        cad_object: CadQuery Workplane or Shape object
        output_dir: Directory to save rendered images
        name: Base filename for the views
        
    Returns:
        List of paths to rendered view images
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    views = []
    
    try:
        import cadquery as cq
        
        if not isinstance(cad_object, cq.Workplane):
            return views
        
        # Export the default isometric SVG view
        svg_path = output_dir / f"{name}_iso.svg"
        cq.exporters.export(cad_object, str(svg_path), exportType="SVG")
        views.append(svg_path)
        logger.info(f"[Renderer] Multi-view rendered: {len(views)} views")
        
    except Exception as e:
        logger.warning(f"[Renderer] Multi-view rendering failed: {e}")
    
    return views
