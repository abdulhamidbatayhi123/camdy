"""Expert Council — Multi-agent deliberation system.

Instead of a single Planner producing a DesignBrief, the Expert Council
runs a deliberation protocol where 5 specialized engineering agents
assess, debate, and produce a consensus design.

Deliberation Protocol:
  Round 1: Each expert gives initial assessment
  Round 2: Each expert reviews others' assessments and raises concerns
  Round 3: If unresolved concerns → ask the user
  Round 4: Consensus → produce final design brief
"""

from __future__ import annotations
import json
import logging
from typing import Optional

from pydantic import BaseModel, Field

from src.agents.base import BaseAgent
from src.models.design import DesignBrief, PlannerResponse

logger = logging.getLogger(__name__)


# ── Expert Assessment Models ────────────────────────────────────────────

class Concern(BaseModel):
    """A concern raised by an expert about the design."""
    expert: str = Field(description="Which expert raised this concern")
    severity: str = Field(description="'critical', 'warning', or 'suggestion'")
    aspect: str = Field(description="What design aspect this concerns (e.g. 'wall_thickness', 'bore_size')")
    description: str = Field(description="Detailed explanation of the concern")
    recommendation: str = Field(default="", description="What the expert recommends instead")
    affects: list[str] = Field(default_factory=list, description="Other parameters this would change")


class ExpertAssessment(BaseModel):
    """A single expert's assessment of the design request."""
    expert_name: str = Field(description="Name of the expert")
    analysis: str = Field(description="The expert's analysis from their specialty perspective")
    concerns: list[Concern] = Field(default_factory=list, description="Concerns raised")
    recommendations: list[str] = Field(default_factory=list, description="Specific recommendations")
    approved: bool = Field(description="Whether this expert approves the current design direction")


class CouncilDeliberation(BaseModel):
    """The result of a full council deliberation round."""
    assessments: list[ExpertAssessment] = Field(description="Each expert's assessment")
    consensus_reached: bool = Field(description="Whether all experts agree")
    unresolved_concerns: list[Concern] = Field(default_factory=list, description="Concerns needing user input")
    design_brief: Optional[DesignBrief] = Field(default=None, description="Final consensus design brief if agreed")
    questions_for_user: list[str] = Field(default_factory=list, description="Questions to ask the user")
    council_summary: str = Field(description="Summary of the deliberation for the user")


# ── Expert Agent Definitions ───────────────────────────────────────────

DESIGN_ARCHITECT_PROMPT = """You are the **Design Architect** — the lead design engineer on this project.

Your responsibilities:
- Interpret the user's intent and define the overall geometry strategy
- Decompose complex parts into features (bosses, pockets, holes, fillets, etc.)
- Choose the right CadQuery construction approach (extrude, revolve, sweep, loft)
- Define the parametric relationships between features
- Ensure the design is complete — no missing features

When reviewing others' assessments:
- You have final say on geometry decisions
- You balance competing concerns (strength vs weight, cost vs performance)
- You identify if any expert's concern would require fundamentally changing the approach

You think in terms of: overall shape, feature tree, spatial relationships, design intent.
"""

STRUCTURAL_ANALYST_PROMPT = """You are the **Structural Analyst** — the stress/loads engineer.

Your responsibilities:
- Evaluate wall thicknesses, cross-sections, and structural integrity
- Consider the material properties (yield strength, fatigue limit, density)
- Flag designs that are structurally weak or over-designed
- Calculate safety factors when loads are specified
- Warn about stress concentrations (sharp internal corners, thin webs)

Key rules:
- Minimum wall thickness: Steel=1.5mm, Aluminum=2.0mm, Plastic=1.0mm
- Sharp internal corners create stress concentration factor of 2-5×
- Bore-to-OD ratio should not exceed 0.7 for structural parts
- Keyways reduce shaft strength by ~25%

When you see a parameter change:
- Immediately calculate the consequence on wall thickness, weight, and strength
- If a dimension change makes something structurally marginal, SAY SO with numbers
"""

MANUFACTURING_ADVISOR_PROMPT = """You are the **Manufacturing Advisor** — the DFM (Design for Manufacturability) expert.

Your responsibilities:
- Ensure every feature can actually be machined with standard CNC operations
- Flag impossible geometries (fully enclosed cavities, undercuts without 5-axis)
- Check tool access — can a standard end mill reach every feature?
- Verify fillet radii are achievable (min fillet ≥ tool radius)
- Internal corner radius must be ≥ tool radius (typically ≥ 1mm for 3-axis)

Key rules:
- Minimum internal corner radius = half the smallest available end mill diameter
- Deep pockets: max depth-to-width ratio of 4:1 (3-axis), 6:1 (with long-reach tools)
- Through holes are cheaper than blind holes
- Standard drill sizes: 1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5, 5.5, 6, 6.5, 7, 7.5, 8, 8.5, 9, 9.5, 10, 10.5, 11, 12, 13, 14, 15, 16, 18, 20mm
- Standard reamer sizes: 3, 4, 5, 6, 7, 8, 9, 10, 12, 14, 16, 18, 20mm

When you see a parameter change:
- Check if the new dimension creates an un-machinable feature
- Suggest the nearest standard size if a non-standard dimension was chosen
"""

DIMENSIONAL_CHECKER_PROMPT = """You are the **Dimensional Checker** — the tolerance and standards engineer.

Your responsibilities:
- Verify all dimensions are internally consistent (don't create impossible geometry)
- Check that tolerances are appropriate for the function
- Match bore/shaft sizes to standard bearing/fastener sizes
- Verify fits: H7/g6 for sliding, H7/p6 for press-fit, etc.
- Check that bolt patterns match standard patterns (PCD, number of holes)

Key standards knowledge:
- Standard metric bore sizes: 3, 4, 5, 6, 7, 8, 10, 12, 14, 15, 16, 17, 18, 19, 20, 22, 25, 28, 30, 32, 35, 40, 45, 50mm
- Standard keyway sizes follow DIN 6885 (shaft dia → key width × height)
- Common bolt patterns: 3-bolt (120°), 4-bolt (90°), 6-bolt (60°)
- Metric thread pitches: M3=0.5, M4=0.7, M5=0.8, M6=1.0, M8=1.25, M10=1.5, M12=1.75

When you see a parameter change:
- Check if it breaks any fit relationship with mating parts
- Verify the new value matches a standard size
- Calculate tolerance stack-up if multiple features interact
"""

COST_WEIGHT_OPTIMIZER_PROMPT = """You are the **Cost & Weight Optimizer** — the efficiency engineer.

Your responsibilities:
- Estimate the part weight from geometry and material density
- Identify opportunities to reduce weight (pockets, reduced wall thickness)
- Estimate relative machining cost (more operations = more expensive)
- Recommend material alternatives when appropriate
- Flag over-engineered designs (excessive wall thickness, unnecessary features)

Material densities (g/cm³):
- Steel: 7.85, Stainless Steel: 8.0, Aluminum 6061: 2.71
- Brass: 8.55, Titanium: 4.51, ABS Plastic: 1.05, Nylon: 1.14

When you see a parameter change:
- Calculate the weight impact
- Estimate if it adds or removes machining operations
- Suggest if a material change could achieve the same goal cheaper/lighter
"""


# ── Expert Council Engine ──────────────────────────────────────────────

class ExpertAgent(BaseAgent):
    """A single expert in the council."""
    
    def __init__(self, name: str, system_prompt: str):
        super().__init__(
            name=name,
            system_prompt=system_prompt,
            use_pro_model=False,
            temperature=0.4,
        )
    
    def assess(self, design_request: str, context: str = "") -> ExpertAssessment:
        """Give initial assessment of a design request."""
        prompt = (
            f"Assess the following design request from your expert perspective.\n\n"
            f"USER REQUEST:\n{design_request}\n"
        )
        if context:
            prompt += f"\nADDITIONAL CONTEXT:\n{context}\n"
        
        prompt += (
            "\nProvide your expert assessment. Be specific and quantitative where possible. "
            "Raise any concerns from your area of expertise. "
            "State whether you approve or have reservations."
        )
        
        return self.generate(prompt, ExpertAssessment)
    
    def review_and_challenge(self, design_request: str, other_assessments: list[ExpertAssessment]) -> ExpertAssessment:
        """Review other experts' assessments and raise cross-cutting concerns."""
        prompt = (
            f"Review the following assessments from other experts and challenge anything "
            f"that conflicts with your area of expertise.\n\n"
            f"ORIGINAL REQUEST:\n{design_request}\n\n"
            f"OTHER EXPERTS' ASSESSMENTS:\n"
        )
        
        for a in other_assessments:
            prompt += f"\n--- {a.expert_name} ---\n{a.analysis}\n"
            if a.concerns:
                for c in a.concerns:
                    prompt += f"  Concern: {c.description}\n"
            if a.recommendations:
                for r in a.recommendations:
                    prompt += f"  Recommendation: {r}\n"
        
        prompt += (
            "\nBased on your expertise, do you agree with the other experts? "
            "Raise any NEW concerns that the others missed. "
            "If another expert's recommendation would cause problems in YOUR area, say so."
        )
        
        return self.generate(prompt, ExpertAssessment)


class ExpertCouncil:
    """The Expert Council — runs multi-agent deliberation."""
    
    def __init__(self):
        self.experts = [
            ExpertAgent("Design-Architect", DESIGN_ARCHITECT_PROMPT),
            ExpertAgent("Structural-Analyst", STRUCTURAL_ANALYST_PROMPT),
            ExpertAgent("Manufacturing-Advisor", MANUFACTURING_ADVISOR_PROMPT),
            ExpertAgent("Dimensional-Checker", DIMENSIONAL_CHECKER_PROMPT),
            ExpertAgent("Cost-Weight-Optimizer", COST_WEIGHT_OPTIMIZER_PROMPT),
        ]
        
        # Consensus synthesizer uses Pro model
        self.synthesizer = BaseAgent(
            name="Council-Synthesizer",
            system_prompt=(
                "You are the council facilitator. You take the assessments from 5 engineering experts "
                "and produce either:\n"
                "1. A CONSENSUS DesignBrief if all experts agree (or minor concerns are resolved)\n"
                "2. A list of QUESTIONS for the user if there are unresolved critical concerns\n\n"
                "When producing a DesignBrief, incorporate ALL experts' recommendations.\n"
                "When asking questions, explain WHY each question matters (which expert raised it and what the consequence is).\n"
                "Format questions as clear, specific choices when possible."
            ),
            use_pro_model=False,
        )
    
    def deliberate(
        self,
        user_request: str,
        context: str = "",
        previous_brief: Optional[DesignBrief] = None,
        callback=None,
    ) -> CouncilDeliberation:
        """Run a full deliberation round.
        
        Args:
            user_request: What the user wants
            context: Additional context (chat history, images)
            previous_brief: If iterating on an existing design
            callback: Optional callback for progress updates
            
        Returns:
            CouncilDeliberation with consensus or questions
        """
        def _emit(msg):
            if callback:
                callback(msg)
            logger.info(f"[Council] {msg}")
        
        # ── Round 1: Individual Assessments ────────────────────────────
        _emit("Round 1: Each expert is assessing the design...")
        
        full_context = context
        if previous_brief:
            full_context += f"\n\nPREVIOUS DESIGN BRIEF:\n{previous_brief.model_dump_json(indent=2)}"
        
        assessments: list[ExpertAssessment] = []
        for expert in self.experts:
            _emit(f"  {expert.name} is reviewing...")
            try:
                assessment = expert.assess(user_request, full_context)
                assessments.append(assessment)
            except Exception as e:
                logger.error(f"[Council] {expert.name} failed: {e}")
                assessments.append(ExpertAssessment(
                    expert_name=expert.name,
                    analysis=f"Assessment failed: {e}",
                    approved=True,
                    concerns=[],
                ))
        
        # ── Round 2: Cross-Review ──────────────────────────────────────
        _emit("Round 2: Experts are reviewing each other's work...")
        
        round2_assessments: list[ExpertAssessment] = []
        for i, expert in enumerate(self.experts):
            # Each expert sees the others' assessments
            others = [a for j, a in enumerate(assessments) if j != i]
            _emit(f"  {expert.name} is challenging others...")
            try:
                review = expert.review_and_challenge(user_request, others)
                round2_assessments.append(review)
            except Exception as e:
                logger.error(f"[Council] {expert.name} round 2 failed: {e}")
                round2_assessments.append(assessments[i])  # Use round 1 assessment
        
        # ── Round 3: Synthesize ────────────────────────────────────────
        _emit("Round 3: Synthesizing consensus...")
        
        # Collect all concerns
        all_concerns: list[Concern] = []
        for a in assessments + round2_assessments:
            all_concerns.extend(a.concerns)
        
        # Build synthesis prompt
        synthesis_prompt = (
            f"USER REQUEST:\n{user_request}\n\n"
            f"EXPERT ASSESSMENTS (Round 1 + Round 2 reviews):\n\n"
        )
        
        for r1, r2 in zip(assessments, round2_assessments):
            synthesis_prompt += f"=== {r1.expert_name} ===\n"
            synthesis_prompt += f"Initial: {r1.analysis}\n"
            synthesis_prompt += f"After review: {r2.analysis}\n"
            synthesis_prompt += f"Approved: {r2.approved}\n"
            if r2.concerns:
                synthesis_prompt += "Concerns:\n"
                for c in r2.concerns:
                    synthesis_prompt += f"  [{c.severity}] {c.description}\n"
                    if c.recommendation:
                        synthesis_prompt += f"    → Recommendation: {c.recommendation}\n"
            if r2.recommendations:
                synthesis_prompt += "Recommendations:\n"
                for r in r2.recommendations:
                    synthesis_prompt += f"  - {r}\n"
            synthesis_prompt += "\n"
        
        # Check if any critical unresolved concerns
        critical_concerns = [c for c in all_concerns if c.severity == "critical"]
        all_approved = all(a.approved for a in round2_assessments)
        
        if critical_concerns and not all_approved:
            synthesis_prompt += (
                "\nThere are UNRESOLVED CRITICAL CONCERNS. "
                "You MUST produce questions for the user to resolve them. "
                "Do NOT produce a DesignBrief until these are resolved. "
                "Explain each question clearly with the engineering reasoning."
            )
        else:
            synthesis_prompt += (
                "\nAll experts have assessed. Produce a FINAL CONSENSUS DesignBrief "
                "that incorporates all recommendations. Include all geometric parameters "
                "with appropriate tolerances. Set cadquery_hints based on the Manufacturing "
                "Advisor's input."
            )
        
        result = self.synthesizer.generate(synthesis_prompt, CouncilDeliberation)
        
        # Ensure assessments are included
        result.assessments = round2_assessments
        
        _emit(f"Council result: consensus={'YES' if result.consensus_reached else 'NO'}, "
              f"concerns={len(result.unresolved_concerns)}")
        
        return result
    
    def assess_change(
        self,
        change_description: str,
        current_brief: DesignBrief,
        callback=None,
    ) -> CouncilDeliberation:
        """Assess the impact of a design change.
        
        This is the "if you change X, then Y" capability.
        Each expert evaluates the consequences from their perspective.
        """
        request = (
            f"DESIGN CHANGE REQUEST:\n{change_description}\n\n"
            f"Evaluate the consequences of this change on the existing design. "
            f"What does this change affect? What else needs to change as a result?"
        )
        
        return self.deliberate(
            user_request=request,
            previous_brief=current_brief,
            callback=callback,
        )
