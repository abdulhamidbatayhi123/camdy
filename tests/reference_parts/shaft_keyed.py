"""Reference part: stepped shaft with keyway (⌀20×80mm, 4mm key slot)."""

from __future__ import annotations

import trimesh

from . import ReferencePartSpec


spec = ReferencePartSpec(
    part_id="mech.shaft_keyed_d20",
    category="mechanical",
    title="Keyed shaft ⌀20×80mm",
    bbox_mm=(20.0, 20.0, 80.0),
    expected_holes=0,
    expected_pockets=1,                  # the keyway slot
    min_feature_mm=1.0,
    bbox_tolerance_mm=0.3,
    volume_tolerance_ratio=0.10,
    notes="Standard keyed shaft. Used to validate revolve + slot subtract ops.",
    tags=["shaft", "rotational", "keyway"],
)


prompts = [
    "Make a keyed shaft, 20mm diameter, 80mm long, with a 4×3mm keyway slot.",
    "Design a ⌀20×80mm shaft with a standard keyway: 4mm wide, 3mm deep.",
    "I need a 20mm shaft 80mm long, single keyway 4mm × 3mm, mild steel.",
]


def build_ground_truth() -> trimesh.Trimesh:
    diameter = 20.0
    length = 80.0
    keyway_w = 4.0
    keyway_d = 3.0
    keyway_len = 30.0  # not full length

    shaft = trimesh.creation.cylinder(radius=diameter / 2, height=length, sections=64)
    shaft.apply_translation([0, 0, length / 2])

    # Keyway slot (visual representation as a box at top of shaft)
    slot = trimesh.creation.box(extents=[keyway_w, keyway_d, keyway_len])
    slot.apply_translation([0, diameter / 2 - keyway_d / 2, length - keyway_len / 2 - 5])

    return trimesh.util.concatenate([shaft, slot])
