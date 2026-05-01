"""Reference part: M8 hex bolt, 30mm shank length."""

from __future__ import annotations
import math
import trimesh
from . import ReferencePartSpec


spec = ReferencePartSpec(
    part_id="mech.hex_bolt_m8x30",
    category="mechanical",
    title="M8 hex bolt x 30mm",
    bbox_mm=(13.0, 13.0, 35.0),
    expected_holes=0,
    expected_threaded=1,
    min_feature_mm=0.5,
    bbox_tolerance_mm=0.5,
    volume_tolerance_ratio=0.20,
    notes="Standard fastener. Validates hex prism + cylinder composition.",
    tags=["fastener", "thread", "ISO"],
)


prompts = [
    "Make a standard M8 hex bolt with a 30mm shank.",
    "Design a hex-head M8 x 30 bolt, ISO standard.",
    "I need an M8x30 hex bolt for steel-on-steel assembly.",
]


def build_ground_truth() -> trimesh.Trimesh:
    af = 13.0
    head_h = 5.0
    shank_d = 8.0
    shank_l = 30.0
    r = af / math.sqrt(3)
    pts = [
        (r * math.cos(math.pi / 3 * i), r * math.sin(math.pi / 3 * i))
        for i in range(6)
    ]
    from shapely.geometry import Polygon
    head = trimesh.creation.extrude_polygon(Polygon(pts), height=head_h)

    shank = trimesh.creation.cylinder(radius=shank_d / 2, height=shank_l, sections=64)
    shank.apply_translation([0, 0, head_h + shank_l / 2])

    try:
        return head.union(shank)
    except Exception:
        return trimesh.util.concatenate([head, shank])
