"""Camdy v2 — Reference Part Library.

Hand-authored ground-truth parts used by the accuracy harness. Each part is
a Python module exposing the same three symbols:

    spec : ReferencePartSpec
        Canonical metadata — id, category, prompt examples, expected
        primary feature dimensions, expected face/edge counts, and
        manufacturability constraints.

    build_ground_truth() -> trimesh.Trimesh
        Produces a watertight mesh of the *correct* part. The harness
        compares Camdy's output against this mesh.

    prompts : list[str]
        Natural-language prompts that should all produce a part matching
        ``spec``. The harness runs Camdy on each prompt independently to
        check consistency.

The harness discovers parts by walking this package and looking for any
module that exposes those three symbols.

Categories follow the blueprint:
    mechanical / structural / enclosure / print_native

We ship 8 hand-authored parts in v1; the remaining 22 from
``CAMDY_V2_BLUEPRINT.md §7.1`` are scheduled for Phase 4.5.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class ReferencePartSpec:
    """Canonical metadata for one reference part."""

    part_id: str
    category: str  # 'mechanical' | 'structural' | 'enclosure' | 'print_native'
    title: str

    # Expected primary dimensions (mm). The harness reads these and checks
    # them against Camdy's output's bounding box and feature dims.
    bbox_mm: tuple[float, float, float]

    # Expected feature counts — used as soft equality checks.
    expected_holes: int = 0
    expected_pockets: int = 0
    expected_threaded: int = 0

    # Manufacturability constraints carried for the manufacturability scorer.
    min_wall_mm: Optional[float] = None
    min_feature_mm: Optional[float] = None  # smallest tool / nozzle size
    requires_undercut: bool = False

    # Tolerances applied during diff. ±0.5mm for makers, ±0.1 for engineers.
    bbox_tolerance_mm: float = 0.5
    volume_tolerance_ratio: float = 0.10  # ±10% volume

    # Free-form notes for the dashboard.
    notes: str = ""

    # Tags for filtering / categorization.
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "part_id": self.part_id,
            "category": self.category,
            "title": self.title,
            "bbox_mm": list(self.bbox_mm),
            "expected_holes": self.expected_holes,
            "expected_pockets": self.expected_pockets,
            "expected_threaded": self.expected_threaded,
            "min_wall_mm": self.min_wall_mm,
            "min_feature_mm": self.min_feature_mm,
            "requires_undercut": self.requires_undercut,
            "bbox_tolerance_mm": self.bbox_tolerance_mm,
            "volume_tolerance_ratio": self.volume_tolerance_ratio,
            "notes": self.notes,
            "tags": list(self.tags),
        }


def discover_reference_parts() -> list[dict[str, Any]]:
    """Walk this package and return all parts that expose the contract.

    Returns a list of ``{spec, build_fn, prompts}`` dicts the harness
    consumes.
    """
    import importlib
    import pkgutil

    found: list[dict[str, Any]] = []
    package_name = __name__
    for _, modname, ispkg in pkgutil.iter_modules(__path__):
        if ispkg:
            continue
        full_name = f"{package_name}.{modname}"
        mod = importlib.import_module(full_name)
        if not all(hasattr(mod, attr) for attr in ("spec", "build_ground_truth", "prompts")):
            continue
        found.append({
            "module_name": full_name,
            "spec": mod.spec,
            "build_fn": mod.build_ground_truth,
            "prompts": list(mod.prompts),
        })
    return found
