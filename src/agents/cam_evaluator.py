"""CAM Evaluator Agent — Validates G-code and identifies manufacturing issues.

Performs both deterministic checks (syntax, collision detection, parameter limits)
and LLM-based assessment (strategy quality, optimization opportunities) to produce
a CAMEvaluationReport. If issues are found, produces a CAMImprovementPlan.
"""

from __future__ import annotations
import logging
import re
from typing import Optional

from src.agents.base import BaseAgent
from src.models.design import DesignBrief
from src.models.evaluation import GeometryStats
from src.models.cam import (
    MachiningStrategy, CAMEvaluationReport, GCodeIssue,
    CAMImprovementPlan, get_material,
)
from src.cam.gcode import validate_gcode

logger = logging.getLogger(__name__)


CAM_EVALUATOR_PROMPT = """You are an expert CNC machinist and quality assurance engineer.

Your task is to evaluate generated G-code for a mechanical part and identify any issues
that would cause problems during actual machining.

## Things to Check:

### Safety (Critical)
- Rapid moves (G0) that might collide with the workpiece or fixtures
- Spindle speed too high for the material/tool combination
- Feed rate too aggressive for the depth of cut
- Missing tool changes between operations requiring different tools
- Missing coolant commands (M8/M9) when cutting metal
- Tool plunging at feed rate instead of plunge rate

### Quality (Warning)
- Finish passes with too large a stepover (will leave scallop marks)
- Missing finishing operation after roughing
- Inconsistent depths of cut (some too deep, some too shallow)
- Feed rate changes that might leave witness marks

### Optimization (Info)
- Unnecessary rapid moves that increase cycle time
- Operations that could be combined
- Better tool selection for specific features

## Scoring (0-10):
- 10: Perfect G-code, ready for production
- 7-9: Minor optimizations possible but safe to run
- 4-6: Some issues that should be fixed
- 1-3: Significant problems, needs rework
- 0: Dangerous, would damage machine or workpiece

## Convergence:
G-code is valid (is_valid=true) if:
- No critical issues
- Overall quality >= 6
- All required operations are present
"""


class CAMEvaluatorAgent(BaseAgent):
    """CAM Evaluator: G-code + Strategy → CAMEvaluationReport.
    
    Combines deterministic validation with LLM-based assessment.
    """

    def __init__(self):
        super().__init__(
            name="CAM-Evaluator",
            system_prompt=CAM_EVALUATOR_PROMPT,
            use_pro_model=False,
        )

    def evaluate(
        self,
        gcode: str,
        strategy: MachiningStrategy,
        brief: DesignBrief,
        geometry_stats: GeometryStats,
        iteration: int,
    ) -> CAMEvaluationReport:
        """Evaluate generated G-code for safety and quality.
        
        Performs deterministic checks first, then uses LLM for deeper analysis.
        
        Args:
            gcode: Complete G-code program string
            strategy: The machining strategy used to generate it
            brief: Original design brief
            geometry_stats: Part geometry
            iteration: Current CAM iteration
            
        Returns:
            CAMEvaluationReport with issues and quality score
        """
        # === Phase 1: Deterministic checks ===
        det_issues = self._deterministic_checks(gcode, strategy, geometry_stats)
        
        # === Phase 2: LLM-based assessment ===
        prompt_parts = [
            f"Evaluate the following G-code for a {brief.part_name} ({brief.part_type}).\n",
            f"MATERIAL: {strategy.material}",
            f"GEOMETRY: {geometry_stats.bounding_box_x:.1f} × "
            f"{geometry_stats.bounding_box_y:.1f} × "
            f"{geometry_stats.bounding_box_z:.1f} mm\n",
            f"MACHINING STRATEGY ({len(strategy.operations)} operations):",
        ]
        
        for op in strategy.operations:
            prompt_parts.append(
                f"  Op {op.operation_id}: {op.operation_type} — "
                f"T{op.tool.tool_number} D{op.tool.diameter}mm "
                f"S{op.spindle_speed} F{op.feed_rate}"
            )
        
        # Show first 200 lines of G-code (avoid context overflow)
        gcode_lines = gcode.split("\n")
        gcode_preview = "\n".join(gcode_lines[:200])
        if len(gcode_lines) > 200:
            gcode_preview += f"\n... ({len(gcode_lines) - 200} more lines)"
        
        prompt_parts.extend([
            f"\nG-CODE ({len(gcode_lines)} lines):",
            f"```gcode\n{gcode_preview}\n```",
        ])
        
        if det_issues:
            prompt_parts.append(f"\nDETERMINISTIC ISSUES ALREADY FOUND:")
            for issue in det_issues:
                prompt_parts.append(f"  [{issue.severity}] {issue.description}")
        
        prompt_parts.append(
            f"\nThis is CAM iteration {iteration}. Evaluate thoroughly."
        )
        
        prompt = "\n".join(prompt_parts)
        
        logger.info(f"[CAM-Evaluator] Evaluating G-code ({len(gcode_lines)} lines)")
        
        report = self.generate(prompt, CAMEvaluationReport)
        report.iteration = iteration
        
        # Merge deterministic issues into the report
        for issue in det_issues:
            if not any(i.description == issue.description for i in report.issues):
                report.issues.insert(0, issue)
        
        # Override is_valid if critical deterministic issues exist
        has_critical = any(i.severity == "critical" for i in report.issues)
        if has_critical:
            report.is_valid = False
        
        # Fill in metrics
        report.total_cutting_moves = sum(1 for l in gcode_lines if l.strip().startswith("G1"))
        report.total_rapid_moves = sum(1 for l in gcode_lines if l.strip().startswith("G0"))
        report.total_tool_changes = gcode.count("M6") + gcode.count("M06")
        
        logger.info(
            f"[CAM-Evaluator] Valid: {report.is_valid}, "
            f"Quality: {report.overall_quality}/10, "
            f"Issues: {len(report.issues)}"
        )
        
        return report
    
    def create_improvement_plan(
        self,
        report: CAMEvaluationReport,
        iteration: int,
    ) -> CAMImprovementPlan:
        """Create an improvement plan from a CAM evaluation report.
        
        Args:
            report: The evaluation report with identified issues
            iteration: Current iteration (plan targets iteration + 1)
            
        Returns:
            CAMImprovementPlan with specific fixes
        """
        critical_fixes = []
        param_changes = []
        strategy_changes = []
        
        for issue in report.issues:
            if issue.severity == "critical":
                fix = issue.fix_suggestion or issue.description
                critical_fixes.append(fix)
            elif issue.category in ("feed_rate", "spindle", "depth_of_cut"):
                param_changes.append(issue.fix_suggestion or issue.description)
            else:
                strategy_changes.append(issue.fix_suggestion or issue.description)
        
        # Add improvements from the report
        for imp in report.improvements:
            if imp not in strategy_changes:
                strategy_changes.append(imp)
        
        return CAMImprovementPlan(
            iteration=iteration + 1,
            critical_fixes=critical_fixes,
            parameter_changes=param_changes,
            strategy_changes=strategy_changes,
            summary=report.summary,
        )
    
    def _deterministic_checks(
        self,
        gcode: str,
        strategy: MachiningStrategy,
        geometry_stats: GeometryStats,
    ) -> list[GCodeIssue]:
        """Run deterministic G-code validation checks.
        
        These are things we can verify algorithmically without LLM.
        """
        issues: list[GCodeIssue] = []
        lines = gcode.strip().split("\n")
        
        # 1. Basic syntax validation
        is_valid, syntax_issues = validate_gcode(gcode)
        for si in syntax_issues:
            issues.append(GCodeIssue(
                severity="critical" if "No cutting moves" in si else "warning",
                category="syntax",
                description=si,
                fix_suggestion=f"Fix: {si}",
            ))
        
        # 2. Check for rapid moves below Z=0 (potential collision)
        for i, line in enumerate(lines, 1):
            stripped = line.strip()
            if stripped.startswith("G0") or stripped.startswith("G00"):
                z_match = re.search(r'Z(-?\d+\.?\d*)', stripped)
                if z_match:
                    z_val = float(z_match.group(1))
                    if z_val < 0:
                        issues.append(GCodeIssue(
                            severity="critical",
                            category="collision",
                            description=f"Rapid move (G0) to Z={z_val} below workpiece surface",
                            line_number=i,
                            fix_suggestion="Change G0 to G1 with appropriate feed rate, or ensure Z is above material",
                        ))
        
        # 3. Check spindle speed reasonability
        material = get_material(strategy.material)
        for i, line in enumerate(lines, 1):
            s_match = re.search(r'S(\d+)', line.strip())
            if s_match:
                rpm = int(s_match.group(1))
                if rpm > 15000:
                    issues.append(GCodeIssue(
                        severity="warning",
                        category="spindle",
                        description=f"Spindle speed S{rpm} unusually high (line {i})",
                        line_number=i,
                        fix_suggestion=f"Reduce to reasonable range for {material.display_name}",
                    ))
                elif rpm < 100:
                    issues.append(GCodeIssue(
                        severity="warning",
                        category="spindle",
                        description=f"Spindle speed S{rpm} very low (line {i})",
                        line_number=i,
                    ))
        
        # 4. Check feed rate limits
        for i, line in enumerate(lines, 1):
            f_match = re.search(r'F(\d+\.?\d*)', line.strip())
            if f_match:
                feed = float(f_match.group(1))
                if feed > 5000:
                    issues.append(GCodeIssue(
                        severity="warning",
                        category="feed_rate",
                        description=f"Feed rate F{feed} very high at line {i}",
                        line_number=i,
                        fix_suggestion="Verify feed rate is appropriate for material and tool",
                    ))
                elif feed < 10 and feed > 0:
                    issues.append(GCodeIssue(
                        severity="info",
                        category="feed_rate",
                        description=f"Feed rate F{feed} very slow at line {i}",
                        line_number=i,
                    ))
        
        # 5. Check that program has proper end
        if "M30" not in gcode and "M2" not in gcode:
            issues.append(GCodeIssue(
                severity="warning",
                category="syntax",
                description="No program end command (M30 or M2)",
                fix_suggestion="Add M30 at the end of the program",
            ))
        
        return issues
