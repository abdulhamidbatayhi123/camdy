import logging
from typing import List, Dict, Any, Optional
from src.agents.base import BaseAgent

logger = logging.getLogger(__name__)

ARCHITECT_SYSTEM_PROMPT = """
You are the Project Camdy CAD Architect. Your role is to generate precise, manufacturable 3D code.

## OUTPUT STANDARDS:
1. Prefer CadQuery (Python) for complex mechanical parts.
2. Ensure all solids are manifold (watertight).
3. Use parametric variables for all critical dimensions (anchored in the manifest).
4. Do NOT output meshes; output B-rep logic.

## SKILLS:
- execute_cadquery(): Create solids using workplanes, fillets, and booleans.
- generate_openscad(): Use for simple CSG-based parts if requested.
- parse_video_sequence(): Analyze frame-by-frame geometric evolution (logical only).
"""

class ArchitectAgent(BaseAgent):
    def __init__(self, model_name: str = "gemini-1.5-pro"):
        super().__init__(model_name, ARCHITECT_SYSTEM_PROMPT)

    async def generate_cad_code(self, design_brief: Dict[str, Any], vision_context: Optional[str] = None) -> Dict[str, Any]:
        """Generates the code to build the 3D model."""
        
        prompt = f"Design Brief: {design_brief}\n"
        if vision_context:
            prompt += f"Vision Context: {vision_context}\n"
        
        prompt += "\nGenerate the CadQuery script. Output as JSON with 'code' and 'format' fields."
        
        response = await self.generate(prompt)
        return response
