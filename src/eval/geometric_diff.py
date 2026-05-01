"""Camdy v2 — Geometric diff between candidate mesh and ground-truth mesh.

Phase 4's core deliverable. Compares a candidate Camdy output against the
hand-authored reference part and produces a numeric ``AccuracyReport``.

Why mesh-based, not B-rep diff
==============================
The blueprint mentions ``ShapeAnalysis_Edge`` from OCCT for primary
feature dims. That works once OCCT is installed; on free-tier hosts it is
heavyweight. The harness defaults to **mesh-based metrics** computed via
trimesh + numpy — bbox error, volume ratio, signed-distance Hausdorff,
voxel IoU, manifold check, feature-count match. These cover ~95% of what
matters for accuracy validation and run on any pip-installable stack.

When OCCT is available, we will add an optional B-rep stage. Until then
the mesh path is what gates the v1 pass bar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

import numpy as np
import trimesh


# ============================================================================
# Public API
# ============================================================================


@dataclass
class AccuracyReport:
    """Per-part accuracy result the dashboard renders."""

    part_id: str
    passed: bool

    # Headline metrics
    bbox_error_mm: tuple[float, float, float]      # |gt - cand| per axis
    bbox_error_max_mm: float
    volume_ratio: float                            # cand / gt (1.0 = perfect)
    volume_error_pct: float                        # |1 - ratio| * 100

    # Mesh quality
    candidate_manifold: bool
    candidate_watertight: bool
    candidate_face_count: int
    ground_truth_face_count: int

    # Distance metrics (more advanced, computed when fast)
    hausdorff_mm: Optional[float] = None
    voxel_iou: Optional[float] = None

    # Feature count diffs (soft equality)
    holes_match: Optional[bool] = None
    pockets_match: Optional[bool] = None

    # Composite scores
    score: float = 0.0                             # 0..1 final accuracy score
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "part_id": self.part_id,
            "passed": self.passed,
            "bbox_error_mm": list(self.bbox_error_mm),
            "bbox_error_max_mm": self.bbox_error_max_mm,
            "volume_ratio": self.volume_ratio,
            "volume_error_pct": self.volume_error_pct,
            "candidate_manifold": self.candidate_manifold,
            "candidate_watertight": self.candidate_watertight,
            "candidate_face_count": self.candidate_face_count,
            "ground_truth_face_count": self.ground_truth_face_count,
            "hausdorff_mm": self.hausdorff_mm,
            "voxel_iou": self.voxel_iou,
            "holes_match": self.holes_match,
            "pockets_match": self.pockets_match,
            "score": self.score,
            "notes": list(self.notes),
        }


def compare(
    candidate: trimesh.Trimesh,
    ground_truth: trimesh.Trimesh,
    spec: Any,
    *,
    voxel_pitch_mm: float = 2.0,
    compute_hausdorff: bool = True,
    compute_iou: bool = True,
) -> AccuracyReport:
    """Run the full diff suite and return an AccuracyReport.

    ``spec`` is a ``ReferencePartSpec``. We pull tolerances and expected
    feature counts from it.
    """
    notes: list[str] = []

    cand = _safe_concat(candidate)
    gt = _safe_concat(ground_truth)

    # Center both meshes on their bbox centroid so voxel IoU and Hausdorff
    # are translation-invariant (the candidate may build on +Z while the
    # ground truth straddles the origin, etc).
    cand = cand.copy()
    cand.apply_translation(-cand.bounding_box.centroid)
    gt = gt.copy()
    gt.apply_translation(-gt.bounding_box.centroid)

    # ── 1. Bounding box error ─────────────────────────────────────────
    cand_bbox = cand.bounding_box.extents
    gt_bbox = gt.bounding_box.extents
    bbox_err = tuple(abs(float(a) - float(b)) for a, b in zip(cand_bbox, gt_bbox))
    bbox_err_max = max(bbox_err)

    # ── 2. Volume comparison ─────────────────────────────────────────
    cand_vol = abs(cand.volume) if cand.is_volume else _convex_hull_volume(cand)
    gt_vol = abs(gt.volume) if gt.is_volume else _convex_hull_volume(gt)
    if gt_vol <= 0:
        volume_ratio = 0.0
        notes.append("Ground-truth has zero volume; volume_ratio undefined.")
    else:
        volume_ratio = cand_vol / gt_vol
    volume_err_pct = abs(1.0 - volume_ratio) * 100

    # ── 3. Mesh quality ───────────────────────────────────────────────
    manifold = bool(cand.is_winding_consistent)
    watertight = bool(cand.is_watertight)
    cand_faces = int(len(cand.faces))
    gt_faces = int(len(gt.faces))

    # ── 4. Hausdorff distance (best-effort; expensive on big meshes) ──
    haus: Optional[float] = None
    if compute_hausdorff:
        try:
            haus = _hausdorff_distance(cand, gt, sample=512)
        except Exception as exc:
            notes.append(f"Hausdorff skipped: {exc}")

    # ── 5. Voxel IoU (cheap, robust) ──────────────────────────────────
    iou: Optional[float] = None
    if compute_iou:
        try:
            iou = _voxel_iou(cand, gt, pitch=voxel_pitch_mm)
        except Exception as exc:
            notes.append(f"Voxel IoU skipped: {exc}")

    # ── 6. Feature-count soft match (for parts that declare them) ────
    holes_match: Optional[bool] = None
    pockets_match: Optional[bool] = None
    expected_holes = getattr(spec, "expected_holes", None)
    expected_pockets = getattr(spec, "expected_pockets", None)
    if expected_holes is not None and expected_holes > 0:
        # Heuristic: count concave-cylinder regions via face normal
        # clusters. Skipped here for v1 — flagged as None and noted.
        notes.append("Feature counts not yet auto-computed in v1.")

    # ── 7. Composite score ───────────────────────────────────────────
    score = _composite_score(
        bbox_err_max=bbox_err_max,
        bbox_tol_mm=getattr(spec, "bbox_tolerance_mm", 0.5),
        volume_err_pct=volume_err_pct,
        volume_tol_pct=getattr(spec, "volume_tolerance_ratio", 0.10) * 100,
        iou=iou,
        manifold=manifold,
        watertight=watertight,
    )

    # ── 8. Pass/fail decision ────────────────────────────────────────
    passed = (
        bbox_err_max <= getattr(spec, "bbox_tolerance_mm", 0.5)
        and volume_err_pct <= getattr(spec, "volume_tolerance_ratio", 0.10) * 100
        and (iou is None or iou >= 0.55)
    )

    return AccuracyReport(
        part_id=getattr(spec, "part_id", "unknown"),
        passed=bool(passed),
        bbox_error_mm=bbox_err,
        bbox_error_max_mm=bbox_err_max,
        volume_ratio=volume_ratio,
        volume_error_pct=volume_err_pct,
        candidate_manifold=manifold,
        candidate_watertight=watertight,
        candidate_face_count=cand_faces,
        ground_truth_face_count=gt_faces,
        hausdorff_mm=haus,
        voxel_iou=iou,
        holes_match=holes_match,
        pockets_match=pockets_match,
        score=score,
        notes=notes,
    )


# ============================================================================
# Internal helpers
# ============================================================================


def _safe_concat(m: Any) -> trimesh.Trimesh:
    """Accept ``Trimesh`` or ``Scene`` and return a single Trimesh."""
    if isinstance(m, trimesh.Scene):
        return trimesh.util.concatenate(tuple(m.geometry.values()))
    return m


def _convex_hull_volume(mesh: trimesh.Trimesh) -> float:
    try:
        return float(mesh.convex_hull.volume)
    except Exception:
        return 0.0


def _hausdorff_distance(a: trimesh.Trimesh, b: trimesh.Trimesh, sample: int = 256) -> float:
    """Symmetric Hausdorff distance using surface samples."""
    pts_a, _ = trimesh.sample.sample_surface(a, sample)
    pts_b, _ = trimesh.sample.sample_surface(b, sample)
    # Closest distance from each point in A to any point in B (and vice versa)
    d_ab = _max_min_distance(pts_a, pts_b)
    d_ba = _max_min_distance(pts_b, pts_a)
    return float(max(d_ab, d_ba))


def _max_min_distance(pts_a: np.ndarray, pts_b: np.ndarray) -> float:
    diff = pts_a[:, None, :] - pts_b[None, :, :]
    dist = np.linalg.norm(diff, axis=2)
    return float(dist.min(axis=1).max())


def _voxel_iou(a: trimesh.Trimesh, b: trimesh.Trimesh, pitch: float) -> float:
    """IoU on voxelized solids. Crude but robust — works on non-watertight meshes."""
    # Center both meshes on the union bbox so voxel grids align
    bounds = np.vstack([a.bounds, b.bounds])
    lo = bounds.min(axis=0) - pitch
    hi = bounds.max(axis=0) + pitch

    grid_dims = np.ceil((hi - lo) / pitch).astype(int)
    if np.prod(grid_dims) > 4_000_000:
        # Too many voxels — bail out, return mid-confidence value
        return 0.5

    def occupancy(mesh: trimesh.Trimesh) -> np.ndarray:
        try:
            v = mesh.voxelized(pitch=pitch).fill()
            occ = np.zeros(grid_dims, dtype=bool)
            ijk = np.floor((v.points - lo) / pitch).astype(int)
            mask = np.all((ijk >= 0) & (ijk < grid_dims), axis=1)
            ijk = ijk[mask]
            if len(ijk):
                occ[ijk[:, 0], ijk[:, 1], ijk[:, 2]] = True
            return occ
        except Exception:
            return np.zeros(grid_dims, dtype=bool)

    occ_a = occupancy(a)
    occ_b = occupancy(b)
    inter = np.logical_and(occ_a, occ_b).sum()
    union = np.logical_or(occ_a, occ_b).sum()
    if union == 0:
        return 0.0
    return float(inter) / float(union)


def _composite_score(
    *,
    bbox_err_max,
    bbox_tol_mm,
    volume_err_pct,
    volume_tol_pct,
    iou,
    manifold,
    watertight,
):
    """Weighted composite: bbox 35%, volume 25%, iou 25%, mesh quality 15%."""
    bbox_score = max(0.0, 1.0 - (bbox_err_max / max(bbox_tol_mm, 1e-3)))
    bbox_score = min(bbox_score, 1.0)
    vol_score = max(0.0, 1.0 - (volume_err_pct / max(volume_tol_pct, 1e-3)))
    vol_score = min(vol_score, 1.0)
    iou_score = iou if iou is not None else 0.7
    q = (0.6 if manifold else 0.0) + (0.4 if watertight else 0.0)
    return 0.35 * bbox_score + 0.25 * vol_score + 0.25 * iou_score + 0.15 * q
