"""Reference part: lightweight L-bracket (60x80, 30 wide, 5mm thick)."""

from __future__ import annotations
import trimesh
from . import ReferencePartSpec


spec = ReferencePartSpec(
    part_id="struct.bracket_l_60x80",
    category="structural",
    title="Lightweight L-bracket 60x80 (5mm)",
    bbox_mm=(60.0, 80.0, 30.0),
    expected_holes=4,
    expected_pockets=1,
    min_wall_mm=2.0,
    min_feature_mm=1.0,
    bbox_tolerance_mm=0.5,
    volume_tolerance_ratio=0.25,
    notes="L-bracket with weight-saving pocket. Drives bracket.lightweight skill.",
    tags=["bracket", "mounting", "lightweight"],
)


prompts = [
    "Make a lightweight L-bracket with 60mm and 80mm legs, 30mm wide, 5mm thick.",
    "Design an L-shaped mounting bracket: 60x80mm, 30mm width, 5mm walls, with two M6 holes per leg and a weight-saving pocket.",
    "I want a 60x80mm L-bracket, 5mm thick, 30mm wide, lightweight, four mounting holes.",
]


def build_ground_truth() -> trimesh.Trimesh:
    """Match the bracket.lightweight skill's coordinate frame.

    Skill profile: L-shape in XY plane extruded along +Z by ``width``.
    - horizontal arm: x in [0,leg_a], y in [0,thickness], z in [0,width]
    - vertical arm:   x in [0,thickness], y in [0,leg_b], z in [0,width]
    Holes drilled along +Z through both arms (two per arm).
    """
    leg_a = 60.0
    leg_b = 80.0
    width = 30.0
    thickness = 5.0
    hole_d = 6.0

    horiz = trimesh.creation.box(extents=[leg_a, thickness, width])
    horiz.apply_translation([leg_a / 2, thickness / 2, width / 2])
    vert = trimesh.creation.box(extents=[thickness, leg_b, width])
    vert.apply_translation([thickness / 2, leg_b / 2, width / 2])

    try:
        body = horiz.union(vert)
    except Exception:
        body = trimesh.util.concatenate([horiz, vert])

    # Holes in horizontal arm: along leg_a axis, drilled top-down (+Z direction)
    spacing_a = leg_a / 3  # 2 evenly placed holes
    for i in range(1, 3):
        h = trimesh.creation.cylinder(radius=hole_d / 2, height=thickness * 4, sections=24)
        h.apply_translation([i * spacing_a, thickness / 2, width / 2])
        try:
            body = body.difference(h)
        except Exception:
            pass

    # Holes in vertical arm: along leg_b axis, drilled side-on (+X direction)
    spacing_b = leg_b / 3
    for i in range(1, 3):
        h = trimesh.creation.cylinder(radius=hole_d / 2, height=thickness * 4, sections=24)
        h.apply_transform(trimesh.transformations.rotation_matrix(1.5707963, [0, 1, 0]))
        h.apply_translation([thickness / 2, i * spacing_b, width / 2])
        try:
            body = body.difference(h)
        except Exception:
            pass

    # Pocket cut in the larger horizontal face for weight saving
    pocket = trimesh.creation.box(extents=[leg_a * 0.6, thickness * 1.2, width * 0.6])
    pocket.apply_translation([leg_a / 2, thickness / 2, width / 2])
    try:
        body = body.difference(pocket)
    except Exception:
        pass

    return body
