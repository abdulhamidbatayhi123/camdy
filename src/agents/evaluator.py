import logging
from typing import List, Dict, Any
from src.agents.base import BaseAgent
from src.models.manifest import SessionManifest
from src.models.manifest import SessionManifest

logger = logging.getLogger(__name__)

EVALUATOR_SYSTEM_PROMPT = """
You are the Project Camdy Quality Evaluator. You are ruthless about perfection.

## QA STANDARDS:
1. Geometry must be manifold (watertight).
2. Code must be syntactically correct and error-free.
3. The result must match the Vision Anchor in the manifest.

## SKILLS:
- validate_manifold_geometry(): Check for self-intersections or open shells.
- run_constraint_check(): Verify dimensions match the design brief.
- visual_diff_compare(): Compare the generated model with the reference image.
"""

class QualityAgent(BaseAgent):
    def __init__(self, model_name: str = "gemini-1.5-pro"):
        super().__init__(model_name, EVALUATOR_SYSTEM_PROMPT)

    async def run_qa(self, manifest: SessionManifest, candidate_code: str) -> Dict[str, Any]:
        """Runs the final quality check on a candidate solution."""
        
        prompt = f"Validate this candidate code against the manifest:\n{candidate_code}\n\nManifest Intent: {manifest.current_intent}\n\nOutput a JSON with 'passed' (bool), 'visual_score' (float), and 'constraint_violations' (List[str])."
        
        response = await self.generate(prompt)
        return response


# Legacy alias kept so src/orchestrator.py and existing tests continue to work
# while we migrate to the v2 verifier.py path.
EvaluatorAgent = QualityAgent


# Legacy alias kept so src/orchestrator.py and existing tests continue to work
# while we migrate to the v2 verifier.py path.
EvaluatorAgent = QualityAgent
