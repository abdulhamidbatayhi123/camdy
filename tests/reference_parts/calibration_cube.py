"""Reference part: 3D-printer calibration cube with X/Y/Z markings (20mm)."""

from __future__ import annotations

import trimesh

from . import ReferencePartSpec


spec = ReferencePartSpec(
    part_id="print.calibration_cube_20",
    category="print_native",
    title="Printer calibration cube 20mm",
    bbox_mm=(20.0, 20.0, 20.0),
    expected_holes=0,
    expected_pockets=3,                  # X, Y, Z embossed letters as recesses
    min_wall_mm=0.4,                     # standard FDM nozzle
    min_feature_mm=0.4,
    bbox_tolerance_mm=0.3,
    volume_tolerance_ratio=0.10,
    notes="The classic XYZ-cube. Tiny features test min-feature-size scoring.",
    tags=["3D-print", "calibration", "FDM"],
)


prompts = [
    "Make a standard 20mm 3D-printer calibration cube with X, Y, Z embossed on three faces.",
    "Design a 20×20×20mm calibration cube with letter markers on the X, Y, Z faces.",
    "I need an XYZ calibration cube, 20mm, for FDM print testing.",
]


def build_ground_truth() -> trimesh.Trimesh:
    s = 20.0
    cube = trimesh.creation.box(extents=[s, s, s])
    cube.apply_translation([0, 0, s / 2])
    # The X/Y/Z letter recesses are visually approximated as small box pockets
    # on three faces. Volume ratio + bbox is what gets checked.
    pockets = []
    pocket_extents = [3.0, 3.0, 0.6]
    # X face (+X)
    p = trimesh.creation.box(extents=[pocket_extents[2], pocket_extents[0], pocket_extents[1]])
    p.apply_translation([s / 2 - pocket_extents[2] / 2, 0, s / 2])
    pockets.append(p)
    # Y face (+Y)
    p = trimesh.creation.box(extents=[pocket_extents[0], pocket_extents[2], pocket_extents[1]])
    p.apply_translation([0, s / 2 - pocket_extents[2] / 2, s / 2])
    pockets.append(p)
    # Z face (+Z)
    p = trimesh.creation.box(extents=[pocket_extents[0], pocket_extents[1], pocket_extents[2]])
    p.apply_translation([0, 0, s - pocket_extents[2] / 2])
    pockets.append(p)

    return trimesh.util.concatenate([cube] + pockets)
