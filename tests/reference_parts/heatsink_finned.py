"""Reference part: linear-finned aluminum heatsink (40×40×25, 6 fins)."""

from __future__ import annotations

import trimesh

from . import ReferencePartSpec


spec = ReferencePartSpec(
    part_id="enc.heatsink_finned_40x40",
    category="enclosure",
    title="Finned heatsink 40×40 (6 fins)",
    bbox_mm=(40.0, 40.0, 25.0),
    expected_holes=2,                  # mounting holes through base
    expected_pockets=5,                # 5 gaps between 6 fins
    min_wall_mm=1.0,                   # fin thickness
    min_feature_mm=1.0,
    bbox_tolerance_mm=0.5,
    volume_tolerance_ratio=0.20,
    notes="Validates linear pattern (extrude N times) skill.",
    tags=["heatsink", "fins", "thermal"],
)


prompts = [
    "Make a 40×40×25mm aluminum heatsink with 6 vertical fins and two ⌀3 mounting holes through the base.",
    "Design a finned heatsink: 40×40mm base, 6mm tall base, 6 fins each 2mm thick × 19mm tall.",
    "I want a CPU-style heatsink, 40×40 footprint, 6 parallel fins, 2 mounting holes in the base.",
]


def build_ground_truth() -> trimesh.Trimesh:
    base_x = 40.0
    base_y = 40.0
    base_h = 6.0
    fin_count = 6
    fin_thickness = 2.0
    fin_height = 19.0

    base = trimesh.creation.box(extents=[base_x, base_y, base_h])
    base.apply_translation([0, 0, base_h / 2])

    fins = []
    spacing = base_x / fin_count
    start = -base_x / 2 + spacing / 2
    for i in range(fin_count):
        fin = trimesh.creation.box(extents=[fin_thickness, base_y, fin_height])
        fin.apply_translation([start + i * spacing, 0, base_h + fin_height / 2])
        fins.append(fin)

    holes = []
    for sx in (-1, 1):
        h = trimesh.creation.cylinder(radius=1.5, height=base_h + 1, sections=24)
        h.apply_translation([sx * (base_x / 2 - 5), 0, base_h / 2])
        holes.append(h)

    return trimesh.util.concatenate([base] + fins + holes)
