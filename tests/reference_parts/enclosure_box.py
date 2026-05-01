"""Reference part: small electronics enclosure."""

from __future__ import annotations
import trimesh
from . import ReferencePartSpec


spec = ReferencePartSpec(
    part_id="enc.electronics_box_60x40",
    category="enclosure",
    title="Electronics enclosure 60x40x25",
    bbox_mm=(60.0, 40.0, 25.0),
    expected_holes=4,
    expected_pockets=1,
    min_wall_mm=2.0,
    min_feature_mm=1.0,
    bbox_tolerance_mm=0.5,
    volume_tolerance_ratio=0.25,
    notes="Generic project box. Tests shell + corner bosses pattern.",
    tags=["enclosure", "electronics"],
)


prompts = [
    "Design a small electronics enclosure: 60x40x25mm outer, 2mm walls, with corner screw bosses.",
    "Make a project box for an Arduino Nano. Outer 60x40x25mm, 2mm walls, four corner screw holes for the lid.",
    "I want a 60x40x25mm electronics box, hollow with 2mm walls, four M3 screw bosses.",
]


def build_ground_truth() -> trimesh.Trimesh:
    L, W, H = 60.0, 40.0, 25.0
    wall = 2.0

    outer = trimesh.creation.box(extents=[L, W, H])
    outer.apply_translation([0, 0, H / 2])

    cavity = trimesh.creation.box(extents=[L - 2 * wall, W - 2 * wall, H - wall + 0.4])
    cavity.apply_translation([0, 0, wall + (H - wall) / 2])

    try:
        body = outer.difference(cavity)
    except Exception:
        body = outer

    # Corner screw bosses
    for sx in (-1, 1):
        for sy in (-1, 1):
            b = trimesh.creation.cylinder(radius=2.5, height=H - wall, sections=24)
            b.apply_translation([
                sx * (L / 2 - wall - 3),
                sy * (W / 2 - wall - 3),
                wall + (H - wall) / 2,
            ])
            try:
                body = body.union(b)
            except Exception:
                pass

    return body
