"""Reference part: 20-tooth spur gear (module 2, bore 12, face 10)."""

from __future__ import annotations
import math
import trimesh
from . import ReferencePartSpec


spec = ReferencePartSpec(
    part_id="mech.spur_gear_20t_m2",
    category="mechanical",
    title="20-tooth spur gear (m2, bore 12)",
    bbox_mm=(44.0, 44.0, 10.0),
    expected_holes=1,
    expected_pockets=20,
    min_wall_mm=2.0,
    min_feature_mm=0.5,
    bbox_tolerance_mm=0.5,
    volume_tolerance_ratio=0.20,
    notes="Power transmission demo part. Used in skill gear.spur validation.",
    tags=["gear", "rotational", "transmission"],
)


prompts = [
    "Make a 20-tooth spur gear with module 2 and a 12mm bore, 10mm thick.",
    "Design a spur gear: 20 teeth, module 2.0, face width 10mm, central hole 12mm.",
    "I need a 20T m=2 spur gear, 10mm wide, 12mm bore for a 5HP transmission.",
]


def build_ground_truth() -> trimesh.Trimesh:
    module = 2.0
    teeth = 20
    face = 10.0
    bore_d = 12.0
    pitch_d = module * teeth
    addendum = module
    dedendum = 1.25 * module
    outer_d = pitch_d + 2 * addendum
    root_d = pitch_d - 2 * dedendum
    blank = trimesh.creation.cylinder(radius=outer_d / 2, height=face, sections=128)

    tooth_gap_w = math.pi * module * 0.45
    gap_h = (outer_d - root_d) / 2
    result = blank
    for i in range(teeth):
        theta = 2 * math.pi * i / teeth
        gap = trimesh.creation.box(extents=[tooth_gap_w, gap_h, face + 0.4])
        gap.apply_translation([0, root_d / 2 + gap_h / 2, 0])
        rot = trimesh.transformations.rotation_matrix(theta, [0, 0, 1])
        gap.apply_transform(rot)
        try:
            result = result.difference(gap)
        except Exception:
            pass

    bore = trimesh.creation.cylinder(radius=bore_d / 2, height=face + 1, sections=64)
    try:
        result = result.difference(bore)
    except Exception:
        pass
    return result
