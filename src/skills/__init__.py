"""Camdy v2 — Skills registry."""

from __future__ import annotations
from typing import Any, Callable, Type
from pydantic import BaseModel

# CAD skills
from src.skills.cad import (
    bolt_hex,
    bracket_lightweight,
    cube_calibration,
    enclosure_box,
    flange_round,
    gear_spur,
    heatsink_finned,
    knob_knurled,
    shaft_keyed,
)

# CAM skills
from src.skills.cam import facing as cam_facing


SkillFn = Callable[[BaseModel], BaseModel]


class SkillEntry:
    """Metadata + callable for one skill."""

    def __init__(self, key, category, title, description,
                 input_model, output_model, run,
                 applicable_part_types=()):
        self.key = key
        self.category = category
        self.title = title
        self.description = description
        self.input_model = input_model
        self.output_model = output_model
        self.run = run
        self.applicable_part_types = applicable_part_types

    def to_catalog_entry(self):
        return {
            "key": self.key,
            "category": self.category,
            "title": self.title,
            "description": self.description,
            "input_schema": self.input_model.model_json_schema(),
            "applicable_to": list(self.applicable_part_types),
        }


SKILL_REGISTRY = {
    "gear.spur": SkillEntry(
        key="gear.spur", category="cad", title="Spur Gear",
        description="Spur gear with module, teeth, face width, bore.",
        input_model=gear_spur.SpurGearInput,
        output_model=gear_spur.SpurGearOutput,
        run=gear_spur.run,
        applicable_part_types=("gear",),
    ),
    "bracket.lightweight": SkillEntry(
        key="bracket.lightweight", category="cad", title="Lightweight L-Bracket",
        description="L-bracket with weight-saving pocket and mounting holes.",
        input_model=bracket_lightweight.BracketInput,
        output_model=bracket_lightweight.BracketOutput,
        run=bracket_lightweight.run,
        applicable_part_types=("bracket",),
    ),
    "shaft.keyed": SkillEntry(
        key="shaft.keyed", category="cad", title="Keyed Shaft",
        description="Cylindrical shaft with a keyway slot.",
        input_model=shaft_keyed.ShaftKeyedInput,
        output_model=shaft_keyed.ShaftKeyedOutput,
        run=shaft_keyed.run,
        applicable_part_types=("shaft",),
    ),
    "bolt.hex": SkillEntry(
        key="bolt.hex", category="cad", title="Hex-Head Bolt",
        description="Standard hex-head bolt: hex prism + cylindrical shank.",
        input_model=bolt_hex.HexBoltInput,
        output_model=bolt_hex.HexBoltOutput,
        run=bolt_hex.run,
        applicable_part_types=("bolt",),
    ),
    "flange.round": SkillEntry(
        key="flange.round", category="cad", title="Round Flange",
        description="Round flange: plate + central bore + bolt-hole pattern.",
        input_model=flange_round.RoundFlangeInput,
        output_model=flange_round.RoundFlangeOutput,
        run=flange_round.run,
        applicable_part_types=("flange",),
    ),
    "knob.knurled": SkillEntry(
        key="knob.knurled", category="cad", title="Knurled Knob",
        description="Knurled grip knob with central shaft bore.",
        input_model=knob_knurled.KnobKnurledInput,
        output_model=knob_knurled.KnobKnurledOutput,
        run=knob_knurled.run,
        applicable_part_types=("knob",),
    ),
    "cube.calibration": SkillEntry(
        key="cube.calibration", category="cad", title="Calibration Cube",
        description="3D-print calibration cube with X/Y/Z face markers.",
        input_model=cube_calibration.CalibrationCubeInput,
        output_model=cube_calibration.CalibrationCubeOutput,
        run=cube_calibration.run,
        applicable_part_types=("cube",),
    ),
    "enclosure.box": SkillEntry(
        key="enclosure.box", category="cad", title="Electronics Enclosure",
        description="Hollow project box with corner screw bosses.",
        input_model=enclosure_box.EnclosureBoxInput,
        output_model=enclosure_box.EnclosureBoxOutput,
        run=enclosure_box.run,
        applicable_part_types=("enclosure", "housing"),
    ),
    "heatsink.finned": SkillEntry(
        key="heatsink.finned", category="cad", title="Finned Heatsink",
        description="Linear-finned heatsink with mounting holes through the base.",
        input_model=heatsink_finned.HeatsinkFinnedInput,
        output_model=heatsink_finned.HeatsinkFinnedOutput,
        run=heatsink_finned.run,
        applicable_part_types=("heatsink",),
    ),
    "cam.facing": SkillEntry(
        key="cam.facing", category="cam", title="Facing Pass",
        description="Facing toolpath that levels stock to a target Z.",
        input_model=cam_facing.FacingInput,
        output_model=cam_facing.FacingOutput,
        run=cam_facing.run,
        applicable_part_types=(),
    ),
}


def get_skill(key):
    if key not in SKILL_REGISTRY:
        raise KeyError(f"Unknown skill key: {key}. Available: {sorted(SKILL_REGISTRY)}")
    return SKILL_REGISTRY[key]


def catalog_for_planagent(category=None):
    entries = SKILL_REGISTRY.values()
    if category:
        entries = [e for e in entries if e.category == category]
    return [e.to_catalog_entry() for e in entries]


__all__ = ["SkillEntry", "SKILL_REGISTRY", "get_skill", "catalog_for_planagent"]
