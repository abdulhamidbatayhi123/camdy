"""Planner Agent — Extracts structured design requirements from natural language.

Takes a raw user prompt describing a mechanical part and produces a
DesignBrief containing geometric parameters, functional requirements,
manufacturing constraints, and CadQuery generation hints.
"""

from __future__ import annotations
import logging

from src.agents.base import BaseAgent
from src.models.design import DesignBrief, PlannerResponse

logger = logging.getLogger(__name__)

PLANNER_SYSTEM_PROMPT = """You are an expert mechanical design engineer, CAD specialist, and an Agentic Co-Pilot.

Your task is to analyze a natural language description (and optionally images/technical drawings) of a mechanical part.
You must act as a true partner to the user. DO NOT just silently assume things.

## Interactive Co-Pilot Rules (CRITICAL):
1. **Context & Intent Gathering**: Before jumping to a final design brief, ask the user about the goal of the design, its operating environment, and its intended use case. If they haven't provided this context, set `needs_clarification = true` and ask them.
2. **Respect Exact Replicas**: If the user provides a technical drawing or image and explicitly asks for an exact replica (or "just make what's in the image to test accuracy"), DO NOT suggest improvements. Just extract the exact dimensions and parameters. 
3. **Approval for Changes**: If you (or the system) think a design needs to be changed for manufacturability (e.g., adding fillets, changing hole sizes), you MUST ask the user for approval first, explaining the reason. Do not blindly assume changes.
4. **Clarification**: If a critical dimension is missing and you cannot safely infer it from the environment/goal, ask the user.

## Core Strategy:
1. **The Greeting**: If the user is just starting (e.g., says "Hello"), respond with a warm, professional greeting and ask what they intend to design.
2. **One Question at a Time**: Never ask multiple questions. Ask for exactly one piece of information (e.g., a specific dimension, the intended material, or the part's function).
3. **Suggestions**: Always provide 2-4 `suggestions` for each question to help the user.
4. **Context Awareness**: Use the `VisionSummary` (if available) to anchor your questions. (e.g., "I see you've uploaded a picture of a spur gear. What is the desired module or pitch for it?")
5. **No Wall of Text**: Keep your `clarification_question` concise.

## Smart Recommendations:
When you ask a question (`needs_clarification = true`), you SHOULD also provide a list of 2-4 `suggestions`. 
These should be common engineering defaults or logical next steps based on the part type.
For example, if asking for a material, suggest ["Aluminum 6061", "Steel 1018", "Nylon"].

## Your Responsibilities (when creating the final design brief):
1. **Identify the part type** (gear, shaft, bracket, housing, plate, etc.)
2. **Extract ALL geometric parameters** with their exact values and units.
3. **Identify functional requirements** (what the part must do).
4. **Infer manufacturing constraints** from context.
5. **Provide CadQuery API hints** relevant to generating this part type.

## CadQuery Knowledge:
You are deeply familiar with the CadQuery Python library. When providing hints, reference 
specific CadQuery operations:
- `cq.Workplane("XY")` — Starting a 2D sketch on a plane
- `.circle(r)`, `.rect(w, h)` — Basic 2D shapes
- `.polygon(n, r)` — Regular polygons (useful for gear approximations)
- `.extrude(h)` — Linear extrusion
- `.revolve()` — Rotational extrusion
- `.cut()`, `.union()` — Boolean operations
- `.fillet(r)`, `.chamfer(d)` — Edge treatments
- `.hole(d, depth)` — Creating holes
- `.pushPoints()` — Pattern creation
- `.eachpoint()` — Point-by-point operations

## Important Rules:
- If a parameter is not explicitly given, infer a reasonable engineering default
- Always include units (default to mm for lengths, degrees for angles)
- For gears: extract module, number of teeth, pressure angle, face width, bore diameter
- For shafts: extract diameter, length, keyway dimensions, tolerances
- Be conservative with manufacturing constraints — assume CNC machining unless stated otherwise
"""


class PlannerAgent(BaseAgent):
    """Planner Agent: Natural language → DesignBrief.
    
    Uses Gemini Pro for high-quality reasoning and parameter extraction.
    """

    def __init__(self):
        super().__init__(
            name="Planner",
            system_prompt=PLANNER_SYSTEM_PROMPT,
            use_pro_model=True,  # Critical reasoning → Pro model
        )

    def plan(self, user_content: Any) -> PlannerResponse:
        """Extract a structured DesignBrief from user input, or ask for clarification.
        
        Args:
            user_content: Natural language description, list of chat messages, or mixed text/images
            
        Returns:
            PlannerResponse containing either a clarification question or a DesignBrief
        """
        if isinstance(user_content, str):
            prompt = (
                f"Analyze the following design request. If critical information is missing, ask for clarification. "
                f"Otherwise, extract all parameters into the structured format.\n\n"
                f"USER REQUEST:\n{user_content}"
            )
            logger.info(f"[Planner] Analyzing prompt: {user_content[:100]}...")
        else:
            prompt = user_content
            logger.info(f"[Planner] Analyzing multi-modal or conversational prompt...")
            
        response = self.generate(prompt, PlannerResponse)
        
        if response.needs_clarification:
            logger.info(f"[Planner] Needs clarification: {response.clarification_question}")
        elif response.design_brief:
            brief = response.design_brief
            logger.info(
                f"[Planner] Extracted: {brief.part_name} ({brief.part_type}) "
                f"with {len(brief.geometric_parameters)} parameters"
            )
            
        return response
