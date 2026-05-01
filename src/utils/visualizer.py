"""Headless 3D Visualizer for CadQuery Objects.

Converts CadQuery Workplane/Shape objects to Base64-encoded PNG snapshots.
Enables headless rendering without OpenGL/X11 dependencies.

Strategy: Export to in-memory STL → load with trimesh → render to PNG → Base64.
"""

from __future__ import annotations

import logging
import base64
import io
from typing import Any, Optional

logger = logging.getLogger(__name__)


def generate_base64_snapshot(
    cad_object: Any,
    resolution: tuple[int, int] = (800, 600),
    background_color: tuple[int, int, int, int] = (255, 255, 255, 255),
) -> str:
    """Generate a Base64-encoded PNG snapshot of a CadQuery object.
    
    Headless rendering pipeline:
    1. Export CadQuery object to in-memory STL
    2. Load mesh with trimesh
    3. Render isometric view to PNG
    4. Encode as Base64 data URI
    
    Args:
        cad_object: CadQuery Workplane or Shape object
        resolution: Rendered image dimensions (width, height) in pixels
        background_color: RGBA background color (default: white)
    
    Returns:
        Base64-encoded PNG string (data:image/png;base64,...)
        Ready for embedding in HTML <img> tags or multimodal LLM payloads
    
    Raises:
        ValueError: If rendering fails or cad_object is invalid
    """
    
    try:
        import cadquery as cq
        import trimesh
        import numpy as np
    except ImportError as e:
        raise ImportError(
            f"Missing required dependencies for visualization: {e}. "
            f"Install with: pip install trimesh numpy pyrender"
        ) from e
    
    # ========================================================================
    # STEP 1: Export CadQuery to in-memory STL
    # ========================================================================
    try:
        # Normalize input: convert Workplane to Shape if needed
        if isinstance(cad_object, cq.Workplane):
            solid = cad_object.val()
        else:
            solid = cad_object
        
        # Export to in-memory STL buffer
        stl_buffer = io.BytesIO()
        cq.exporters.export(solid, stl_buffer, exportType="STL")
        stl_buffer.seek(0)
        
        logger.debug("[Visualizer] CadQuery → STL export succeeded")
    
    except Exception as e:
        logger.error(f"[Visualizer] STL export failed: {e}")
        raise ValueError(f"Failed to export CadQuery object to STL: {e}") from e
    
    # ========================================================================
    # STEP 2: Load mesh with trimesh
    # ========================================================================
    try:
        mesh = trimesh.load(stl_buffer, file_type="stl")
        
        # Validate mesh
        if not mesh.is_valid:
            logger.warning("[Visualizer] Mesh is invalid (non-manifold). Attempting to fix...")
            mesh.remove_degenerate_faces()
            mesh.remove_infinite_values()
            mesh.fill_holes()
        
        logger.debug(f"[Visualizer] Mesh loaded: {len(mesh.vertices)} vertices, {len(mesh.faces)} faces")
    
    except Exception as e:
        logger.error(f"[Visualizer] STL → trimesh load failed: {e}")
        raise ValueError(f"Failed to load STL mesh: {e}") from e
    
    # ========================================================================
    # STEP 3: Render isometric view to PNG
    # ========================================================================
    try:
        png_buffer = _render_mesh_to_png(
            mesh,
            resolution=resolution,
            background_color=background_color,
        )
        
        logger.debug(f"[Visualizer] Mesh rendered to PNG: {len(png_buffer)} bytes")
    
    except Exception as e:
        logger.error(f"[Visualizer] Rendering failed: {e}")
        raise ValueError(f"Failed to render mesh to PNG: {e}") from e
    
    # ========================================================================
    # STEP 4: Base64 encode
    # ========================================================================
    try:
        png_buffer.seek(0)
        png_bytes = png_buffer.read()
        b64_string = base64.b64encode(png_bytes).decode("utf-8")
        data_uri = f"data:image/png;base64,{b64_string}"
        
        logger.info(
            f"[Visualizer] Base64 snapshot generated: {len(data_uri)} chars "
            f"({len(png_bytes)} bytes PNG)"
        )
        return data_uri
    
    except Exception as e:
        logger.error(f"[Visualizer] Base64 encoding failed: {e}")
        raise ValueError(f"Failed to encode PNG as Base64: {e}") from e


def _render_mesh_to_png(
    mesh: Any,
    resolution: tuple[int, int] = (800, 600),
    background_color: tuple[int, int, int, int] = (255, 255, 255, 255),
) -> io.BytesIO:
    """Render a trimesh object to PNG using headless rendering.
    
    Strategy: Use matplotlib (headless, no X11 required) or pyrender if available.
    
    Args:
        mesh: trimesh.Trimesh object
        resolution: Image dimensions (width, height)
        background_color: RGBA background
    
    Returns:
        BytesIO buffer containing PNG data
    """
    
    # Try pyrender first (better quality, explicit rendering)
    try:
        import pyrender
        
        logger.debug("[Visualizer] Using pyrender for rendering")
        return _render_with_pyrender(mesh, resolution, background_color)
    
    except ImportError:
        logger.debug("[Visualizer] pyrender not available, trying matplotlib")
    
    except Exception as e:
        logger.warning(f"[Visualizer] pyrender rendering failed: {e}, trying matplotlib")
    
    # Fallback to matplotlib (always available)
    try:
        return _render_with_matplotlib(mesh, resolution, background_color)
    except Exception as e:
        logger.error(f"[Visualizer] matplotlib rendering also failed: {e}")
        raise


def _render_with_pyrender(
    mesh: Any,
    resolution: tuple[int, int],
    background_color: tuple[int, int, int, int],
) -> io.BytesIO:
    """Render mesh using pyrender (high-quality, explicit rendering)."""
    import pyrender
    import matplotlib.pyplot as plt
    import matplotlib
    
    # Ensure headless backend (no X11)
    matplotlib.use("Agg")
    
    # Create scene
    scene = pyrender.Mesh.from_trimesh(mesh)
    pyr_scene = pyrender.Scene(
        [scene],
        bg_color=background_color[:3],  # RGB only for pyrender
        ambient_light=np.array([0.6, 0.6, 0.6, 1.0]),  # type: ignore
    )
    
    # Set up isometric camera
    # Isometric angle: looking from (1, 1, 1) direction
    camera = pyrender.PerspectiveCamera(yfov=np.pi / 3.0)  # type: ignore
    
    # Position camera for isometric-like view
    cam_distance = max(mesh.extents) * 2
    camera_pose = np.array([
        [1.0, 0.0, 0.0, cam_distance * 0.7],
        [0.0, 1.0, 0.0, cam_distance * 0.7],
        [0.0, 0.0, 1.0, cam_distance],
        [0.0, 0.0, 0.0, 1.0],
    ])
    pyr_scene.add(camera, pose=camera_pose)
    
    # Add lighting
    light = pyrender.DirectionalLight(intensity=2.0)
    pyr_scene.add(light, pose=camera_pose)
    
    # Render to PNG
    png_image = pyrender.Mesh.render(
        [mesh],
        resolution=resolution,
        ambient_light=np.array([0.6, 0.6, 0.6]),  # type: ignore
    )
    
    # Encode to PNG buffer
    png_buffer = io.BytesIO()
    import PIL.Image
    PIL.Image.fromarray(png_image).save(png_buffer, format="PNG")
    png_buffer.seek(0)
    
    return png_buffer


def _render_with_matplotlib(
    mesh: Any,
    resolution: tuple[int, int],
    background_color: tuple[int, int, int, int],
) -> io.BytesIO:
    """Render mesh using matplotlib (always available, basic rendering)."""
    import matplotlib
    matplotlib.use("Agg")  # Headless backend
    
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d import Axes3D
    import numpy as np
    
    # Create figure
    fig = plt.figure(figsize=(resolution[0] / 100, resolution[1] / 100), dpi=100)
    ax = fig.add_subplot(111, projection="3d")
    
    # Plot mesh
    vertices = mesh.vertices
    faces = mesh.faces
    
    ax.plot_trisurf(
        vertices[:, 0],
        vertices[:, 1],
        vertices[:, 2],
        triangles=faces,
        alpha=0.8,
        edgecolor="none",
        cmap="viridis",
    )
    
    # Set background color (normalize to 0-1)
    bg_r, bg_g, bg_b, _ = [c / 255.0 for c in background_color]
    fig.patch.set_facecolor((bg_r, bg_g, bg_b))
    ax.set_facecolor((bg_r, bg_g, bg_b))
    
    # Isometric-like view
    ax.view_init(elev=20, azim=45)
    
    # Remove axes for cleaner output
    ax.set_xlabel("X")
    ax.set_ylabel("Y")
    ax.set_zlabel("Z")
    
    # Render to PNG buffer
    png_buffer = io.BytesIO()
    plt.savefig(png_buffer, format="PNG", bbox_inches="tight", dpi=100)
    png_buffer.seek(0)
    plt.close(fig)
    
    return png_buffer


def generate_svg_preview(cad_object: Any) -> str:
    """Generate a 2D SVG top-down view of a CadQuery object.
    
    Lighter weight than 3D rendering; useful for quick previews.
    
    Args:
        cad_object: CadQuery Workplane or Shape
    
    Returns:
        SVG string (not Base64 encoded)
    """
    import cadquery as cq
    
    try:
        # Export to SVG
        svg_buffer = io.StringIO()
        
        if isinstance(cad_object, cq.Workplane):
            solid = cad_object.val()
        else:
            solid = cad_object
        
        svg_data = cq.exporters.getSvgString(solid)
        
        logger.debug("[Visualizer] SVG preview generated")
        return svg_data
    
    except Exception as e:
        logger.warning(f"[Visualizer] SVG generation failed: {e}")
        return ""



def export_to_stl_base64(cad_object: Any) -> Optional[str]:
    """Export a CadQuery object to a Base64-encoded STL string.
    
    Used for real-time 3D streaming to the frontend.
    
    Args:
        cad_object: CadQuery Workplane or Shape
    
    Returns:
        Base64-encoded STL string (binary format)
    """
    import cadquery as cq
    import io
    import base64
    
    try:
        if isinstance(cad_object, cq.Workplane):
            solid = cad_object.val()
        else:
            solid = cad_object
        
        stl_buffer = io.BytesIO()
        cq.exporters.export(solid, stl_buffer, exportType="STL")
        stl_buffer.seek(0)
        
        stl_bytes = stl_buffer.read()
        b64_string = base64.b64encode(stl_bytes).decode("utf-8")
        
        return b64_string
    except Exception as e:
        logger.error(f"[Visualizer] STL Base64 export failed: {e}")
        return None
