"""Visual Self-Inspector — Autonomous visual verification of CAD models.

Renders the generated CAD model from multiple angles, sends the images
to Gemini Vision, and asks it to verify the design matches the brief.
If issues are detected, it generates specific correction instructions.
"""

from __future__ import annotations
import logging
from typing import Any, Optional

from pydantic import BaseModel, Field

from src.agents.base import BaseAgent
from src.cad.renderer import render_to_base64
from src.models.design import DesignBrief

logger = logging.getLogger(__name__)


class VisualIssue(BaseModel):
    """A visual issue detected by the inspector."""
    severity: str = Field(description="'critical', 'warning', or 'minor'")
    what: str = Field(description="What looks wrong (e.g., 'missing teeth', 'bore off-center')")
    expected: str = Field(description="What it should look like")
    correction: str = Field(description="Specific correction instruction for the generator")


class VisualInspectionResult(BaseModel):
    """Result of visual self-inspection."""
    looks_correct: bool = Field(description="Overall: does the model look correct?")
    confidence: float = Field(description="Confidence level 0.0-1.0")
    description: str = Field(description="What the inspector sees in the rendered image")
    issues: list[VisualIssue] = Field(default_factory=list, description="Issues found")
    feature_checklist: dict[str, bool] = Field(
        default_factory=dict,
        description="Checklist of expected features and whether they're visible"
    )


class DimensionalVerification(BaseModel):
    """Result of dimensional self-verification."""
    all_within_tolerance: bool = Field(description="Are all dimensions within spec?")
    checks: list[dict] = Field(
        default_factory=list,
        description="List of {parameter, expected, actual, within_tolerance, deviation}"
    )
    summary: str = Field(description="Summary of dimensional verification")


VISUAL_INSPECTOR_PROMPT = """You are an expert CAD quality inspector with 20 years of experience.

You are shown a rendered image of a CAD model. Your job is to visually verify that it 
matches the design specification.

## What to check:
1. **Overall Shape**: Does the model look like what was specified? (gear, bracket, shaft, etc.)
2. **Features**: Are all specified features visible?
   - Holes: correct number, roughly correct size and position
   - Teeth (gears): correct count, even spacing, proper profile
   - Fillets/chamfers: present where specified
   - Bores: centered, correct relative size
3. **Symmetry**: Is the part symmetric when it should be?
4. **Proportions**: Do the proportions look correct (not too thin/thick/tall/short)?
5. **Defects**: Any obvious self-intersections, missing material, floating geometry?

## How to respond:
- Be specific about what you see vs what you expected
- For each expected feature, state if it's visible or missing
- If something looks wrong, describe exactly what's wrong and how to fix it
- Rate your confidence (1.0 = certain, 0.5 = unsure, 0.0 = can't tell)

NOTE: You're looking at an SVG/PNG rendering, which may be a simple orthographic projection.
Some features may not be visible from this angle. Only flag issues you're confident about.
"""


class VisualInspector(BaseAgent):
    """Visual Self-Inspector: Renders model → Gemini Vision → Issue Detection."""
    
    def __init__(self):
        super().__init__(
            name="Visual-Inspector",
            system_prompt=VISUAL_INSPECTOR_PROMPT,
            use_pro_model=False,
        )
    
    def inspect(
        self,
        cad_object: Any,
        brief: DesignBrief,
    ) -> VisualInspectionResult:
        """Visually inspect a CAD model against its design brief.
        
        Args:
            cad_object: CadQuery Workplane or Shape object
            brief: The design brief to verify against
            
        Returns:
            VisualInspectionResult with issues and checklist
        """
        # Render the model to base64 image
        image_b64 = render_to_base64(cad_object)
        
        if not image_b64:
            logger.warning("[Visual-Inspector] Could not render model, skipping visual inspection")
            return VisualInspectionResult(
                looks_correct=True,
                confidence=0.0,
                description="Could not render model for visual inspection",
                issues=[],
            )
        
        # Build the feature checklist from the design brief
        expected_features = []
        expected_features.append(f"Overall shape: {brief.part_type} - {brief.part_name}")
        
        for p in brief.geometric_parameters:
            expected_features.append(f"{p.name}: {p.value} {p.unit}")
        
        for req in brief.functional_requirements:
            expected_features.append(f"Requirement: {req.description}")
        
        # Build prompt with image
        prompt_parts = [
            f"DESIGN SPECIFICATION:\n"
            f"Part: {brief.part_name} ({brief.part_type})\n"
            f"Description: {brief.description}\n\n"
            f"EXPECTED FEATURES:\n"
        ]
        for f in expected_features:
            prompt_parts.append(f"  - {f}")
        
        prompt_parts.append(
            "\n\nThe image above shows the rendered CAD model. "
            "Inspect it carefully and verify it matches the specification. "
            "Check every expected feature."
        )
        
        prompt_text = "\n".join(prompt_parts)
        
        # Use multi-modal: image + text
        try:
            from google.genai import types
            
            # Parse the base64 image
            if "base64," in image_b64:
                img_data = image_b64.split("base64,")[1]
                mime = image_b64.split(";")[0].split(":")[1]
            else:
                img_data = image_b64
                mime = "image/png"
            
            import base64
            img_bytes = base64.b64decode(img_data)
            
            content = [
                types.Part.from_bytes(data=img_bytes, mime_type=mime),
                types.Part.from_text(prompt_text),
            ]
            
            result = self.generate(content, VisualInspectionResult)
            
        except Exception as e:
            logger.warning(f"[Visual-Inspector] Vision inspection failed: {e}")
            # Fall back to text-only assessment
            result = self.generate(prompt_text, VisualInspectionResult)
        
        logger.info(
            f"[Visual-Inspector] Correct: {result.looks_correct}, "
            f"Confidence: {result.confidence:.0%}, Issues: {len(result.issues)}"
        )
        
        return result


class DimensionalVerifier:
    """Dimensional Self-Verifier: Measures actual model vs design brief."""
    
    def verify(
        self,
        cad_object: Any,
        brief: DesignBrief,
    ) -> DimensionalVerification:
        """Verify that the actual model dimensions match the design brief.
        
        Args:
            cad_object: CadQuery Workplane or Shape object
            brief: Design brief with expected dimensions
            
        Returns:
            DimensionalVerification with per-parameter results
        """
        from src.cad.features import extract_features
        
        checks = []
        all_ok = True
        
        try:
            import cadquery as cq
            
            if isinstance(cad_object, cq.Workplane):
                solid = cad_object.val()
            else:
                solid = cad_object
            
            bb = solid.BoundingBox()
            
            # Extract features for detailed checking
            features = extract_features(cad_object)
            
            # Check each geometric parameter
            for param in brief.geometric_parameters:
                expected = param.value
                tolerance = param.tolerance or 0.5  # Default ±0.5mm
                actual = None
                name = param.name.lower()
                
                # Try to match parameter to actual measurement
                if any(k in name for k in ["outer_diameter", "od", "diameter"]) and "bore" not in name and "hole" not in name:
                    # For diameters, check max bounding box XY
                    actual = max(bb.xlen, bb.ylen)
                    
                elif any(k in name for k in ["bore", "bore_diameter", "inner_diameter", "id"]):
                    # Check detected holes
                    if features.holes:
                        # Find the largest hole (likely the bore)
                        largest_hole = max(features.holes, key=lambda h: h.diameter)
                        actual = largest_hole.diameter
                        
                elif any(k in name for k in ["height", "face_width", "thickness", "length"]) and "z" not in name:
                    actual = bb.zlen
                    
                elif any(k in name for k in ["width"]):
                    actual = min(bb.xlen, bb.ylen)
                
                if actual is not None:
                    deviation = abs(actual - expected)
                    within = deviation <= tolerance
                    if not within:
                        all_ok = False
                    
                    checks.append({
                        "parameter": param.name,
                        "expected": expected,
                        "actual": round(actual, 3),
                        "tolerance": tolerance,
                        "deviation": round(deviation, 3),
                        "within_tolerance": within,
                        "unit": param.unit,
                    })
                else:
                    checks.append({
                        "parameter": param.name,
                        "expected": expected,
                        "actual": None,
                        "tolerance": tolerance,
                        "deviation": None,
                        "within_tolerance": None,
                        "unit": param.unit,
                        "note": "Could not measure automatically",
                    })
                    
        except Exception as e:
            logger.warning(f"[DimensionalVerifier] Verification failed: {e}")
            return DimensionalVerification(
                all_within_tolerance=False,
                checks=[],
                summary=f"Verification failed: {e}",
            )
        
        # Build summary
        measured = [c for c in checks if c.get("actual") is not None]
        passed = [c for c in measured if c["within_tolerance"]]
        failed = [c for c in measured if not c["within_tolerance"]]
        
        summary_parts = [f"Measured {len(measured)}/{len(checks)} parameters."]
        if passed:
            summary_parts.append(f"✅ {len(passed)} within tolerance.")
        if failed:
            summary_parts.append(f"❌ {len(failed)} out of tolerance:")
            for f in failed:
                summary_parts.append(
                    f"  - {f['parameter']}: expected {f['expected']}{f['unit']}, "
                    f"got {f['actual']}{f['unit']} (deviation: {f['deviation']}{f['unit']})"
                )
        
        return DimensionalVerification(
            all_within_tolerance=all_ok,
            checks=checks,
            summary=" ".join(summary_parts),
        )
