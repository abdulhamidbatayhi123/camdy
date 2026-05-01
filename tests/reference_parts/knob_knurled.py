"""Reference part: knurled control knob."""

from __future__ import annotations
import math
import trimesh
from . import ReferencePartSpec


spec = ReferencePartSpec(
    part_id="print.knob_knurled_d30",
    category="print_native",
    title="Knurled control knob D30",
    bbox_mm=(30.0, 30.0, 20.0),
    expected_holes=1,
    expected_pockets=18,
    min_wall_mm=2.0,
    min_feature_mm=0.4,
    bbox_tolerance_mm=0.5,
    volume_tolerance_ratio=0.20,
    notes="Knurled grip knob with central shaft bore.",
    tags=["knob", "knurl", "ergonomic"],
)


prompts = [
    "Make a knurled control knob: 30mm diameter, 20mm tall, with a 6mm shaft bore.",
    "Design a knurled knob D30 x 20mm for a 6mm shaft, with 18 grip flutes around the circumference.",
    "I need a 3D-printable knob with knurled grip - 30mm OD, 20mm tall, fits a 6mm shaft.",
]


def build_ground_truth() -> trimesh.Trimesh:
    od = 30.0
    height = 20.0
    bore_d = 6.0
    flutes = 18
    flute_depth = 1.2

    body = trimesh.creation.cylinder(radius=od / 2, height=height, sections=128)
    body.apply_translation([0, 0, height / 2])

    bore = trimesh.creation.cylinder(radius=bore_d / 2, height=height + 2, sections=32)
    bore.apply_translation([0, 0, height / 2])
    try:
        body = body.difference(bore)
    except Exception:
        pass

    # Subtract knurl flutes (matches skill: knurled = subtractive grooves)
    for i in range(flutes):
        theta = 2 * math.pi * i / flutes
        flute = trimesh.creation.cylinder(
            radius=flute_depth / 2, height=height + 1, sections=16,
        )
        flute.apply_translation([
            (od / 2 - flute_depth / 2) * math.cos(theta),
            (od / 2 - flute_depth / 2) * math.sin(theta),
            height / 2,
        ])
        try:
            body = body.difference(flute)
        except Exception:
            pass

    return body
