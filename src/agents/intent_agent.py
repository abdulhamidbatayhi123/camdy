"""Camdy v2 — IntentAgent.

Stage 1 of the v2 pipeline. Parses a multimodal prompt (text + optional images
+ optional video frames) into a strict ``DesignBriefStrict`` that downstream
agents can plan against.

Replaces the multimodal logic that previously lived in:
    - orchestrator.parse_video_context
    - planner.py extraction logic

Single responsibility: turn unstructured user intent into a typed brief.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

from src.agents.base import BaseAgent
from src.models.flow_skill import (
    DesignBriefStrict,
    DimensionalConstraint,
    LoadRequirement,
    MaterialConstraint,
)
from src.models.manifest import VisionAnchor


logger = logging.getLogger(__name__)


INTENT_SYSTEM_PROMPT = """You are the Camdy IntentAgent.

Your job: convert the user's intent (text + any attached images or video
frames) into a strict ``DesignBriefStrict`` JSON object. You DO NOT design,
plan, or generate code. You only extract the brief.

Hard rules:
1. Output exactly the requested JSON schema — no commentary.
2. If the user provided images, describe extracted geometric features in
   ``functional_goals`` so PlanAgent can reason about them.
3. If a value is uncertain, pick a reasonable default for the inferred
   persona and add a note in ``functional_goals`` like
   "ASSUMPTION: ... (low confidence — confirm with user)".
4. Never fabricate dimensions you have no basis for. Use the
   ``dimensions`` envelope conservatively.
5. ``geometric_parameters`` should be the minimum set the part type needs
   (e.g. for a gear: teeth, module, face_width, bore).
"""


class IntentAgent(BaseAgent):
    """Multimodal brief extractor (Gemini 2.5 Pro Vision)."""

    def __init__(self) -> None:
        super().__init__(
            name="IntentAgent",
            system_prompt=INTENT_SYSTEM_PROMPT,
            use_pro_model=True,
        )

    async def extract_brief(
        self,
        user_text: str,
        vision_anchors: Optional[list[VisionAnchor]] = None,
        image_b64_list: Optional[list[str]] = None,
        video_frames_b64: Optional[list[str]] = None,
    ) -> DesignBriefStrict:
        """Run extraction. Returns a strict brief or raises on failure."""
        anchor_summary = ""
        if vision_anchors:
            anchor_summary = "\n".join(
                f"- {a.part_type}: features={a.key_features}, "
                f"dims={a.estimated_dimensions}, conf={a.confidence}"
                for a in vision_anchors
            )

        prompt = f"""User text:
{user_text}

Existing vision anchors (if any):
{anchor_summary or '(none)'}

Output a DesignBriefStrict JSON. Required fields: part_name, part_type,
description, material (MaterialConstraint), dimensions
(DimensionalConstraint), load_requirements (list, can be empty),
geometric_parameters (dict), functional_goals (list of strings)."""

        # NOTE: Real multimodal call passes image_b64_list / video_frames_b64
        # through the Gemini Parts API. The current BaseAgent.generate signature
        # is text-only; we degrade gracefully here and let PlanAgent fill gaps.
        # TODO(v2.1): extend BaseAgent.generate_multimodal signature.
        raw = await self.generate_structured(
            prompt=prompt,
            response_schema=DesignBriefStrict,
        )

        if isinstance(raw, DesignBriefStrict):
            return raw
        if isinstance(raw, dict):
            return DesignBriefStrict(**raw)
        if isinstance(raw, str):
            return DesignBriefStrict(**json.loads(raw))
        raise TypeError(f"Unexpected IntentAgent response type: {type(raw)}")

    # ------------------------------------------------------------------
    # Defensive fallback used when the LLM is unavailable (e.g. tests)
    # ------------------------------------------------------------------

    @staticmethod
    def synthetic_brief_from_text(user_text: str) -> DesignBriefStrict:
        """Lightweight fallback used by tests / offline mode.

        Pulls a part_type token from the prompt and pre-fills sensible
        geometric parameters for known skills so the offline pipeline can
        run end to end without an LLM key. Real production runs go through
        ``extract_brief`` which uses Gemini multimodal extraction.
        """
        import re
        text = user_text.lower()

        part_type = "custom"
        # Order matters: more specific tokens first to avoid false matches
        # (e.g. a "knob with 6mm shaft bore" should be a knob, not a shaft)
        for token in ("calibration cube", "calibration", "knob", "knurled",
                      "heatsink", "enclosure", "housing", "project box",
                      "electronics box", "bracket",
                      "flange", "bolt", "gear", "shaft", "cube", "box"):
            if token in text:
                part_type = token
                break

        # Defaults indexed by skill applicability
        params: dict[str, float] = {}
        envelope = (100.0, 100.0, 100.0)
        if part_type == "gear":

            m = re.search(r"(\d+)\s*[-]?\s*(?:tooth|teeth)", text)
            teeth = int(m.group(1)) if m else 20
            m = re.search(r"module\s*(\d+(?:\.\d+)?)", text)
            module = float(m.group(1)) if m else 2.0
            m = re.search(r"(\d+(?:\.\d+)?)\s*mm\s*bore", text)
            bore = float(m.group(1)) if m else 12.0
            m = re.search(r"(\d+(?:\.\d+)?)\s*mm\s*(?:thick|face|wide)", text)
            face = float(m.group(1)) if m else 10.0
            params = {
                "module_mm": module, "teeth": teeth,
                "face_width_mm": face, "bore_diameter_mm": bore,
            }
            envelope = (module * teeth + 4 * module, module * teeth + 4 * module, face)
        elif part_type == "bracket":
            params = {
                "leg_a_length_mm": 60.0, "leg_b_length_mm": 80.0,
                "width_mm": 30.0, "thickness_mm": 5.0,
                "leg_a_holes": 2, "leg_b_holes": 2,
                "hole_diameter_mm": 6.0,
                "pocket_enabled": True,
            }
            envelope = (60.0, 80.0, 30.0)
        elif part_type == "shaft":
            params = {"diameter_mm": 20.0, "length_mm": 80.0,
                      "keyway_width_mm": 4.0, "keyway_depth_mm": 3.0}
            envelope = (20.0, 20.0, 80.0)
        elif part_type == "flange":
            params = {"outer_diameter_mm": 80.0, "bore_diameter_mm": 30.0,
                      "thickness_mm": 8.0, "bolt_count": 4,
                      "bolt_diameter_mm": 6.0, "pcd_mm": 60.0}
            envelope = (80.0, 80.0, 8.0)
        elif part_type == "bolt":
            params = {"af_mm": 13.0, "head_height_mm": 5.0,
                      "shank_diameter_mm": 8.0, "shank_length_mm": 30.0}
            envelope = (13.0, 13.0, 35.0)
        elif part_type in ("enclosure", "housing", "project box",
                            "electronics box", "box"):
            part_type = "enclosure"
            params = {"length_mm": 60.0, "width_mm": 40.0,
                      "height_mm": 25.0, "wall_mm": 2.0,
                      "boss_diameter_mm": 5.0}
            envelope = (60.0, 40.0, 25.0)
        elif part_type == "heatsink":
            params = {"base_length_mm": 40.0, "base_width_mm": 40.0,
                      "base_height_mm": 6.0, "fin_count": 6,
                      "fin_thickness_mm": 2.0, "fin_height_mm": 19.0,
                      "mounting_hole_diameter_mm": 3.0}
            envelope = (40.0, 40.0, 25.0)
        elif part_type in ("knob", "knurled"):
            part_type = "knob"
            params = {"diameter_mm": 30.0, "height_mm": 20.0,
                      "bore_diameter_mm": 6.0, "flute_count": 18,
                      "flute_depth_mm": 1.2}
            envelope = (30.0, 30.0, 20.0)
        elif part_type in ("cube", "calibration", "calibration cube"):
            part_type = "cube"
            params = {"size_mm": 20.0, "pocket_width_mm": 3.0,
                      "pocket_depth_mm": 0.6}
            envelope = (20.0, 20.0, 20.0)

        return DesignBriefStrict(
            part_name=f"Untitled {part_type}",
            part_type=part_type,
            description=user_text[:200],
            material=MaterialConstraint(
                name="aluminum_6061",
                yield_strength_mpa=276,
                density_g_cm3=2.7,
                machinability_rating=0.85,
            ),
            dimensions=DimensionalConstraint(
                max_length_mm=envelope[0],
                max_width_mm=envelope[1],
                max_height_mm=envelope[2],
                min_wall_thickness_mm=2.0,
                max_weight_kg=2.0,
            ),
            load_requirements=[],
            geometric_parameters=params,
            functional_goals=[user_text[:100]],
        )
