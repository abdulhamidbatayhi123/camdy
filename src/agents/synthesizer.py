"""Synthesizer Agent — Combines insights from multiple candidates into an improvement plan.

Takes an EvaluationReport and produces a SynthesisPlan that guides the
next generation round. Rather than merging code, it produces structured
instructions on what to retain, correct, or discard.
"""

from __future__ import annotations
import logging

from src.agents.base import BaseAgent
from src.models.evaluation import EvaluationReport
from src.models.synthesis import SynthesisPlan

logger = logging.getLogger(__name__)

SYNTHESIZER_SYSTEM_PROMPT = """You are an expert design synthesis engineer.

Your task is to analyze the evaluation report for multiple candidate designs and produce
a structured improvement plan for the next design iteration. You do NOT merge code directly —
instead, you produce clear, actionable instructions.

## Your Responsibilities:

1. **Identify the Best Foundation**: Determine which candidate's approach should serve as
   the base for the next iteration. Consider execution success, geometry quality, and 
   constraint adherence.

2. **Specify Improvement Actions**: For each aspect that needs to change, create a specific
   action with type:
   - `retain`: Keep this aspect from the best candidate as-is
   - `correct`: Fix a specific issue (describe exactly what's wrong and how to fix it)
   - `discard`: Remove a flawed approach (explain why and what to use instead)
   - `add`: Introduce a new element not present in any candidate

3. **Provide Code-Level Corrections**: If there are CadQuery API usage errors, 
   wrong parameter values, or incorrect construction sequences, specify the exact corrections.

4. **Recommend Strategy**: Based on what worked and what failed, recommend which
   generation strategy should be prioritized for the next round.

5. **Focus Areas**: List the 2-3 most critical areas that need improvement.

## Important Guidelines:
- Be specific and actionable — vague instructions like "make it better" are not helpful
- Reference specific line numbers or code sections when possible
- Consider that generators may make different errors, so address common patterns
- Prioritize actions by importance (1=highest)
- If one candidate nearly converged, focus corrections on its specific gaps
"""


class SynthesizerAgent(BaseAgent):
    """Synthesizer Agent: EvaluationReport → SynthesisPlan.
    
    Uses Gemini Pro for high-quality synthesis reasoning.
    """

    def __init__(self):
        super().__init__(
            name="Synthesizer",
            system_prompt=SYNTHESIZER_SYSTEM_PROMPT,
            use_pro_model=False,  # Flash is fast and capable enough for synthesis
        )

    def synthesize(
        self,
        report: EvaluationReport,
        iteration: int,
    ) -> SynthesisPlan:
        """Produce an improvement plan from an evaluation report.
        
        Args:
            report: Evaluation report from the Evaluator
            iteration: Current iteration (the plan targets iteration+1)
            
        Returns:
            SynthesisPlan with ordered improvement actions
        """
        prompt_parts = [
            f"Based on the following evaluation report from iteration {iteration}, "
            f"produce a structured improvement plan for iteration {iteration + 1}.\n",
            f"CONVERGENCE STATUS: {'✓ CONVERGED' if report.is_converged else '✗ NOT converged'}",
            f"BEST CANDIDATE: {report.best_candidate_id}",
            f"\nCOMPARATIVE SUMMARY:\n{report.comparative_summary}",
        ]
        
        # Include each candidate's scores
        for cs in report.candidate_scores:
            prompt_parts.append(f"\nCANDIDATE {cs.candidate_id} SCORES:")
            prompt_parts.append(f"  Execution: {cs.execution_score}/10")
            prompt_parts.append(f"  Geometry:  {cs.geometry_score}/10")
            prompt_parts.append(f"  Constraint: {cs.constraint_score}/10")
            prompt_parts.append(f"  Manufacturability: {cs.manufacturability_score}/10")
            prompt_parts.append(f"  Overall:   {cs.overall_score}/10")
            
            if cs.strengths:
                prompt_parts.append("  Strengths: " + "; ".join(cs.strengths))
            if cs.weaknesses:
                prompt_parts.append("  Weaknesses: " + "; ".join(cs.weaknesses))
        
        if report.key_issues:
            prompt_parts.append("\nKEY ISSUES TO ADDRESS:")
            for issue in report.key_issues:
                prompt_parts.append(f"  - {issue}")
        
        prompt = "\n".join(prompt_parts)
        
        logger.info(
            f"[Synthesizer] Creating improvement plan for iteration {iteration + 1}"
        )
        
        plan = self.generate(prompt, SynthesisPlan)
        plan.iteration = iteration + 1  # Ensure correct target iteration
        
        logger.info(
            f"[Synthesizer] Plan: {len(plan.actions)} actions, "
            f"strategy={plan.recommended_strategy}, "
            f"focus={plan.focus_areas}"
        )
        return plan
