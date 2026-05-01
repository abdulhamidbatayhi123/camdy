"""Feature extraction from CadQuery models.

Analyzes executed CadQuery solids to extract geometric features
(holes, pockets, faces, edges) that bridge the CAD → CAM gap.
"""

from __future__ import annotations
import logging
import math
from dataclasses import dataclass, field
from typing import Any, Optional

logger = logging.getLogger(__name__)


@dataclass
class HoleFeature:
    """A detected circular hole in the model."""
    center_x: float
    center_y: float
    center_z: float
    diameter: float
    depth: float  # Positive = blind hole depth, -1 = through hole
    is_through: bool = False


@dataclass
class PocketFeature:
    """A detected rectangular pocket or cavity."""
    center_x: float
    center_y: float
    width: float
    length: float
    depth: float


@dataclass 
class BossFeature:
    """A detected raised boss or protrusion."""
    center_x: float
    center_y: float
    width: float
    length: float
    height: float
    is_circular: bool = False


@dataclass
class ExtractedFeatures:
    """All geometric features extracted from a CAD model."""
    holes: list[HoleFeature] = field(default_factory=list)
    pockets: list[PocketFeature] = field(default_factory=list)
    bosses: list[BossFeature] = field(default_factory=list)
    
    # Edge statistics
    num_edges: int = 0
    num_faces: int = 0
    has_fillets: bool = False
    has_chamfers: bool = False
    
    # Symmetry hints
    is_axially_symmetric: bool = False
    
    def summary(self) -> str:
        """Human-readable summary of extracted features."""
        parts = []
        if self.holes:
            parts.append(f"{len(self.holes)} holes (diameters: {', '.join(f'{h.diameter:.1f}mm' for h in self.holes)})")
        if self.pockets:
            parts.append(f"{len(self.pockets)} pockets")
        if self.bosses:
            parts.append(f"{len(self.bosses)} bosses")
        parts.append(f"{self.num_faces} faces, {self.num_edges} edges")
        if self.has_fillets:
            parts.append("has fillets")
        if self.has_chamfers:
            parts.append("has chamfers")
        return "; ".join(parts) if parts else "No features detected"
    
    def to_dict(self) -> dict:
        """Convert to serializable dict for API/JSON."""
        return {
            "holes": [
                {"cx": h.center_x, "cy": h.center_y, "cz": h.center_z,
                 "diameter": h.diameter, "depth": h.depth, "through": h.is_through}
                for h in self.holes
            ],
            "pockets": [
                {"cx": p.center_x, "cy": p.center_y,
                 "w": p.width, "l": p.length, "depth": p.depth}
                for p in self.pockets
            ],
            "bosses": [
                {"cx": b.center_x, "cy": b.center_y,
                 "w": b.width, "l": b.length, "h": b.height, "circular": b.is_circular}
                for b in self.bosses
            ],
            "num_faces": self.num_faces,
            "num_edges": self.num_edges,
            "has_fillets": self.has_fillets,
            "has_chamfers": self.has_chamfers,
            "is_axially_symmetric": self.is_axially_symmetric,
            "summary": self.summary(),
        }


def extract_features(cad_object: Any) -> ExtractedFeatures:
    """Extract geometric features from a CadQuery result.
    
    Analyzes the B-Rep topology to identify holes, pockets,
    bosses, and other manufacturability-relevant features.
    
    Args:
        cad_object: CadQuery Workplane or Shape object
        
    Returns:
        ExtractedFeatures with all detected features
    """
    features = ExtractedFeatures()
    
    try:
        import cadquery as cq
        
        if isinstance(cad_object, cq.Workplane):
            wp = cad_object
        else:
            logger.warning("[FeatureExtractor] Unknown CAD object type")
            return features
        
        solid = wp.val()
        
        # Count faces and edges
        try:
            all_faces = wp.faces().vals()
            all_edges = wp.edges().vals()
            features.num_faces = len(all_faces)
            features.num_edges = len(all_edges)
        except Exception:
            pass
        
        # Detect circular holes by finding cylindrical internal faces
        try:
            _detect_holes(wp, solid, features)
        except Exception as e:
            logger.debug(f"[FeatureExtractor] Hole detection failed: {e}")
        
        # Detect fillet/chamfer edges
        try:
            _detect_edge_treatments(wp, features)
        except Exception as e:
            logger.debug(f"[FeatureExtractor] Edge detection failed: {e}")
        
        # Check axial symmetry
        try:
            bb = solid.BoundingBox()
            x_span = bb.xlen
            y_span = bb.ylen
            if abs(x_span - y_span) / max(x_span, y_span, 0.001) < 0.05:
                features.is_axially_symmetric = True
        except Exception:
            pass
        
        logger.info(f"[FeatureExtractor] Extracted: {features.summary()}")
        
    except Exception as e:
        logger.warning(f"[FeatureExtractor] Feature extraction failed: {e}")
    
    return features


def _detect_holes(wp, solid, features: ExtractedFeatures):
    """Detect circular holes by analyzing cylindrical faces."""
    import cadquery as cq
    from OCP.BRep import BRep_Tool
    from OCP.Geom import Geom_CylindricalSurface
    from OCP.TopAbs import TopAbs_REVERSED
    
    bb = solid.BoundingBox()
    z_min = bb.zmin
    z_max = bb.zmax
    
    try:
        all_faces = wp.faces().vals()
    except Exception:
        return
    
    seen_holes = set()
    
    for face in all_faces:
        try:
            surface = BRep_Tool.Surface_s(face.wrapped)
            
            if isinstance(surface, Geom_CylindricalSurface):
                # This is a cylindrical face — could be a hole
                cylinder = surface
                radius = cylinder.Radius()
                diameter = round(radius * 2, 2)
                
                # Get the axis location (center of cylinder)
                axis = cylinder.Axis()
                loc = axis.Location()
                cx = round(loc.X(), 2)
                cy = round(loc.Y(), 2)
                cz = round(loc.Z(), 2)
                
                # Check if face normal points inward (hole) vs outward (boss)
                orientation = face.wrapped.Orientation()
                is_internal = orientation == TopAbs_REVERSED
                
                # Avoid duplicates (same hole detected from multiple faces)
                hole_key = (cx, cy, diameter)
                if hole_key in seen_holes:
                    continue
                seen_holes.add(hole_key)
                
                if is_internal and diameter > 0.5:  # Min 0.5mm holes
                    # Estimate depth from face bounds
                    face_bb = face.BoundingBox()
                    depth = face_bb.zlen
                    is_through = abs(depth - (z_max - z_min)) < 0.1
                    
                    features.holes.append(HoleFeature(
                        center_x=cx,
                        center_y=cy,
                        center_z=cz,
                        diameter=diameter,
                        depth=depth if not is_through else -1,
                        is_through=is_through,
                    ))
        except Exception:
            continue


def _detect_edge_treatments(wp, features: ExtractedFeatures):
    """Detect fillets and chamfers from edge analysis."""
    try:
        edges = wp.edges().vals()
        
        for edge in edges:
            try:
                from OCP.BRep import BRep_Tool
                from OCP.Geom import Geom_Circle
                
                curve, _, _ = BRep_Tool.Curve_s(edge.wrapped)
                
                # Fillet edges are circular arcs
                if curve is not None and isinstance(curve, Geom_Circle):
                    radius = curve.Radius()
                    if 0.1 < radius < 50:  # Reasonable fillet range
                        features.has_fillets = True
                        break
            except Exception:
                continue
    except Exception:
        pass
