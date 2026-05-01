"""Reference part: 4-bolt round flange."""

from __future__ import annotations
import math
import trimesh
from . import ReferencePartSpec


spec = ReferencePartSpec(
    part_id="mech.flange_4bolt_d80",
    category="mechanical",
    title="4-bolt round flange D80",
    bbox_mm=(80.0, 80.0, 8.0),
    expected_holes=5,
    min_wall_mm=2.0,
    min_feature_mm=1.0,
    bbox_tolerance_mm=0.5,
    volume_tolerance_ratio=0.20,
    notes="Generic round flange. Validates polar pattern hole arrays.",
    tags=["flange", "rotational", "fastening"],
)


prompts = [
    "Design an 80mm-diameter round flange, 8mm thick, with four M6 bolt holes on a 60mm pitch circle and a 30mm central bore.",
    "Make a 4-bolt flange: 80 OD, 30 center bore, four M6 holes on 60 PCD, 8mm thick.",
    "I need a round mounting flange - 80mm OD, 30mm ID, 4 6mm holes evenly spaced on a 60mm PCD.",
]


def build_ground_truth() -> trimesh.Trimesh:
    od = 80.0
    bore_d = 30.0
    thickness = 8.0
    bolt_d = 6.0
    pcd = 60.0

    plate = trimesh.creation.cylinder(radius=od / 2, height=thickness, sections=128)
    plate.apply_translation([0, 0, thickness / 2])

    bore = trimesh.creation.cylinder(radius=bore_d / 2, height=thickness + 2, sections=64)
    bore.apply_translation([0, 0, thickness / 2])
    try:
        plate = plate.difference(bore)
    except Exception:
        pass

    # Bolt holes at 45/135/225/315 to match the skill's offset
    for i in range(4):
        theta = math.pi / 2 * i + math.pi / 4
        x = (pcd / 2) * math.cos(theta)
        y = (pcd / 2) * math.sin(theta)
        h = trimesh.creation.cylinder(radius=bolt_d / 2, height=thickness + 2, sections=24)
        h.apply_translation([x, y, thickness / 2])
        try:
            plate = plate.difference(h)
        except Exception:
            pass

    return plate
