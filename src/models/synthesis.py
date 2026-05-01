"""Pydantic models for synthesis and improvement plans.

These models capture the output of the Synthesizer agent,
which combines insights from multiple candidates into an
actionable improvement plan for the next generation round.
"""

from __future__ import annotations
from pydantic import BaseModel, Field


class ImprovementAction(BaseModel):
    """A specific improvement action to apply in the next iteration."""
    action_type: str = Field(
        description="Type of action: 'retain' (keep from best), 'correct' (fix a specific issue), "
                    "'discard' (remove a flawed approach), 'add' (introduce new element)"
    )
    element: str = Field(
        default="general",
        description="Which design element this action targets (e.g., 'bore', 'teeth_profile', 'fillet')"
    )
    source_candidate_id: int = Field(
        default=-1, 
        description="Which candidate inspired this action (-1 if new)"
    )
    description: str = Field(
        description="Detailed description of what to do"
    )
    priority: int = Field(
        default=1,
        ge=1, le=5,
        description="Priority (1=highest, 5=lowest)"
    )


class SynthesisPlan(BaseModel):
    """Structured improvement plan produced by the Synthesizer agent.
    
    This plan is fed back into the Generator agents to guide
    the next iteration of design candidates.
    """
    iteration: int = Field(description="The iteration this plan targets (next iteration number)")
    
    # What to preserve
    best_approach_summary: str = Field(
        description="Summary of the best approach from evaluated candidates that should "
                    "be the foundation for the next iteration"
    )
    
    # Ordered improvement actions
    actions: list[ImprovementAction] = Field(
        description="Ordered list of improvement actions to apply"
    )
    
    # Specific CadQuery guidance
    code_corrections: list[str] = Field(
        default_factory=list,
        description="Specific code-level corrections or CadQuery API usage fixes"
    )
    
    # Strategy guidance for generators
    recommended_strategy: str = Field(
        default="analytical",
        description="Recommended generation strategy for next round: "
                    "'analytical', 'geometric', 'conservative', or 'hybrid'"
    )
    
    focus_areas: list[str] = Field(
        default_factory=list,
        description="Key areas generators should focus on improving"
    )
