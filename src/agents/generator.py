"""Generator Agent — Produces CadQuery scripts from design requirements.

Uses multiple reasoning strategies to generate diverse candidates.
Each strategy uses a different prompt prefix to encourage varied approaches.
"""

from __future__ import annotations
import logging
from typing import Optional

from pydantic import BaseModel, Field

from src.agents.base import BaseAgent
from src.models.design import DesignBrief
from src.models.synthesis import SynthesisPlan

logger = logging.getLogger(__name__)


class GeneratorOutput(BaseModel):
    """Structured output from the Generator Agent."""
    script: str = Field(description="Complete, executable CadQuery Python script")
    explanation: str = Field(description="Explanation of the design approach used")


# ── Strategy-Specific Prompts ──────────────────────────────────────────
_BASE_PROMPT = (
    "You are an expert CAD engineer who writes CadQuery Python scripts.\n"
    "You produce COMPLETE, EXECUTABLE scripts that run in under 60 seconds.\n"
    "\n"
    "CRITICAL RULES:\n"
    "1. Start with: import cadquery as cq\n"
    "2. You may also import math. Do NOT import numpy or any other library.\n"
    "3. Store the final 3D solid in a variable named 'result'\n"
    "4. The script MUST execute in under 60 seconds\n"
    "5. AVOID complex boolean cut loops - they are EXTREMELY slow\n"
    "6. Use parametric design - define dimensions as variables at the top\n"
    "7. Add comments explaining each step\n"
    "\n"
    "*** DIMENSION ENFORCEMENT — THIS IS THE MOST IMPORTANT RULE ***\n"
    "Your #1 job is getting the dimensions RIGHT. Every dimension in the design brief\n"
    "must appear as a named variable at the top of your script, using the EXACT values given.\n"
    "For example, if the brief says 'width: 60 mm', your script MUST start with:\n"
    "    width = 60  # mm — from design brief\n"
    "Then USE that variable in every relevant CadQuery operation.\n"
    "The bounding box of your final model MUST match the specified dimensions.\n"
    "If a width of 60mm is specified, the model MUST be 60mm wide, NOT 10mm, NOT 40mm.\n"
    "ALWAYS cross-check: 'Does my box/rectangle use the correct variable for each axis?'\n"
    "\n"
    "COMMON MISTAKES TO AVOID:\n"
    "- Using thickness where width should go (swapping X/Y/Z)\n"
    "- Forgetting to use the variable (hardcoding a different number)\n"
    "- Using .rect(thickness, height) instead of .rect(width, height)\n"
    "- Making the part at the wrong scale\n"
    "\n"
    "PERFORMANCE - VERY IMPORTANT:\n"
    "- For gears: build the 2D profile as a polygon (list of points), then extrude ONCE\n"
    "- Do NOT create 20+ separate solids and cut them in a loop - this is too slow\n"
    "- For holes: use .hole() method, not boolean subtraction\n"
    "- For patterns: compute point coordinates mathematically, build one shape\n"
    "\n"
    "CadQuery tips:\n"
    "- cq.Workplane('XY') to start\n"
    "- .rect(width, height) creates a rectangle on the current workplane\n"
    "- .extrude(thickness) extrudes perpendicular to the workplane\n"
    "- For a flat bracket: .rect(WIDTH, HEIGHT).extrude(THICKNESS)\n"
    "- .hole() for bores\n"
    "- .fillet() and .chamfer() for edges\n"
    "- .cut() for subtractive features\n"
)

STRATEGY_PROMPTS = {
    "analytical": (
        _BASE_PROMPT + "\n"
        "STRATEGY: Use precise mathematical formulas and engineering calculations.\n"
        "Calculate all dimensions from first principles. Prioritize accuracy.\n"
        "For gears, calculate pitch diameter, addendum, dedendum from module and teeth count.\n"
    ),
    "geometric": (
        _BASE_PROMPT + "\n"
        "STRATEGY: Focus on geometric construction and spatial relationships.\n"
        "Think about the part as intersections of primitive shapes.\n"
        "Use revolve, loft, and sweep where appropriate.\n"
    ),
    "conservative": (
        _BASE_PROMPT + "\n"
        "STRATEGY: Use the simplest possible approach that meets requirements.\n"
        "Prefer basic operations (box, cylinder, hole) over complex ones.\n"
        "Keep the script short and fast. Minimize boolean operations.\n"
    ),
}

DEFAULT_STRATEGIES = ["analytical", "geometric", "conservative"]

# Temperature per strategy for optimal diversity
STRATEGY_TEMPERATURES = {
    "analytical": 0.3,
    "geometric": 0.7,
    "conservative": 0.5,
}


def get_candidate_strategies(
    num_candidates: int,
    preferred_strategy: Optional[str] = None,
) -> list[str]:
    """Return ordered strategies for a candidate batch.

    Strategy order is rotated to prioritize a preferred strategy, then repeated
    deterministically if num_candidates exceeds the strategy catalog size.
    """
    if num_candidates < 1:
        raise ValueError("num_candidates must be >= 1")

    ordered = list(DEFAULT_STRATEGIES)
    if preferred_strategy in ordered:
        ordered = [preferred_strategy] + [s for s in ordered if s != preferred_strategy]

    selected: list[str] = []
    while len(selected) < num_candidates:
        selected.extend(ordered)

    return selected[:num_candidates]


class GeneratorAgent(BaseAgent):
    """Generator Agent: DesignBrief -> CadQuery Python script."""

    def __init__(self, strategy_name: str = "analytical", use_pro: bool = False):
        strategy = strategy_name if strategy_name in STRATEGY_PROMPTS else "analytical"
        super().__init__(
            name="Generator",
            system_prompt=STRATEGY_PROMPTS[strategy],
            use_pro_model=use_pro,
            temperature=STRATEGY_TEMPERATURES.get(strategy, 0.5),
        )
        self.strategy_name = strategy

    def generate_design(
        self,
        brief: DesignBrief,
        synthesis_plan: Optional[SynthesisPlan] = None,
        expert_context: Optional[str] = None,
        feedback: Optional[str] = None,
    ) -> GeneratorOutput:
        """Generate a CadQuery script from a design brief."""
        prompt_parts = [
            f"Create a CadQuery script for: {brief.part_name}",
            f"Type: {brief.part_type}",
            f"Description: {brief.description}",
            "",
            "Parameters:",
        ]

        prompt_parts.append(f"\nGeneration strategy: {self.strategy_name}")

        for p in brief.geometric_parameters:
            line = f"  - {p.name}: {p.value} {p.unit}"
            if p.tolerance:
                line += f" (tolerance: {p.tolerance})"
            prompt_parts.append(line)

        if brief.functional_requirements:
            prompt_parts.append("\nFunctional Requirements:")
            for r in brief.functional_requirements:
                prompt_parts.append(f"  - {r.description} (priority: {r.priority})")

        if brief.manufacturing_constraints:
            prompt_parts.append("\nManufacturing Constraints:")
            for c in brief.manufacturing_constraints:
                prompt_parts.append(f"  - {c.constraint_type}: {c.description}")

        if brief.cadquery_hints:
            prompt_parts.append(f"\nCadQuery Hints: {', '.join(brief.cadquery_hints)}")

        if feedback:
            prompt_parts.append("\n=== FIX PREVIOUS ERROR ===")
            prompt_parts.append("Your previous attempt failed to execute in Python.")
            prompt_parts.append("Here is the exact Python traceback error:")
            prompt_parts.append(f"```\n{feedback}\n```")
            prompt_parts.append("Fix the code to resolve this error.")

        if synthesis_plan:
            prompt_parts.append("\n=== ITERATION IMPROVEMENT PLAN ===")
            prompt_parts.append(
                f"Build on this summary: {synthesis_plan.best_approach_summary}"
            )

            if synthesis_plan.focus_areas:
                prompt_parts.append("Focus areas:")
                for area in synthesis_plan.focus_areas:
                    prompt_parts.append(f"  - {area}")

            if synthesis_plan.actions:
                prompt_parts.append("Required actions:")
                for action in sorted(synthesis_plan.actions, key=lambda a: a.priority):
                    prompt_parts.append(
                        f"  - [{action.priority}] {action.action_type} {action.element}: {action.description}"
                    )

            if synthesis_plan.code_corrections:
                prompt_parts.append("Code-level corrections:")
                for correction in synthesis_plan.code_corrections:
                    prompt_parts.append(f"  - {correction}")

        if expert_context:
            prompt_parts.append("\n=== EXPERT SKILL CONTEXT ===")
            prompt_parts.append(
                "The following context is produced by specialist engineering skill agents. "
                "Treat these as mandatory checks unless explicitly conflicting with user requirements."
            )
            prompt_parts.append(expert_context)

        # ── DIMENSION CROSS-CHECK (forces the model to verify) ──
        prompt_parts.append("\n=== MANDATORY DIMENSION CROSS-CHECK ===")
        prompt_parts.append("Before writing the script, verify these EXACT values will be used:")
        for p in brief.geometric_parameters:
            prompt_parts.append(f"  ✓ {p.name} = {p.value} {p.unit}")
        prompt_parts.append("Your script variables at the top MUST match these values exactly.")
        prompt_parts.append("The final 'result' bounding box MUST reflect these dimensions.")
        
        prompt_parts.append("\nREMINDER: The script MUST execute in under 60 seconds.")
        prompt_parts.append("Do NOT use numpy. Use only cadquery and math.")
        prompt_parts.append("Assign the final CadQuery object to 'result'.")

        prompt = "\n".join(prompt_parts)

        logger.info(f"[Generator] Generating design for {brief.part_name}")
        output = self.generate(prompt, GeneratorOutput)
        logger.info(f"[Generator] Generated {len(output.script)} char script")
        return output

