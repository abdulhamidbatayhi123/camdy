import logging
from typing import List, Dict, Any
from src.agents.base import BaseAgent
from src.models.manifest import SessionManifest

logger = logging.getLogger(__name__)

SPECIALIST_SYSTEM_PROMPT = """
You are the Project Camdy Manufacturing Specialist. You are a master of the machine shop.

## OBJECTIVES:
1. Identify non-manufacturable features (e.g., sharp internal corners for CNC).
2. Calculate CNC toolpaths or 3D print support strategies.
3. Evaluate material suitability and tolerances.

## SKILLS:
- analyze_3d_print_overhangs(): Check if angles exceed 45 degrees without supports.
- calculate_cnc_toolpaths(): Suggest bit sizes and spindle speeds.
- evaluate_laser_kerf(): Adjust dimensions for beam width.
"""

class ManufacturingAgent(BaseAgent):
    def __init__(self, model_name: str = "gemini-1.5-pro"):
        super().__init__(model_name, SPECIALIST_SYSTEM_PROMPT)

    async def audit_design(self, cad_code: str, method: str = "cnc") -> Dict[str, Any]:
        """Audits the generated CAD code for manufacturing feasibility."""
        
        prompt = f"Audit this {method} design:\n{cad_code}\n\nOutput a JSON with 'is_manufacturable' (bool), 'issues' (List[str]), and 'toolpath_strategy' (Dict)."
        
        response = await self.generate(prompt)
        return response
