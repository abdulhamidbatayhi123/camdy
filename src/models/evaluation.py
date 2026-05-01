"""Pydantic models for design evaluation results.

These models capture the output of the Evaluator agent, including 
per-candidate execution results and comparative analysis reports.
"""

from __future__ import annotations
from typing import Optional
from pydantic import BaseModel, Field


class GeometryStats(BaseModel):
    """Geometric statistics extracted from a CAD model after execution."""
    bounding_box_x: float = Field(description="Bounding box X dimension in mm")
    bounding_box_y: float = Field(description="Bounding box Y dimension in mm")
    bounding_box_z: float = Field(description="Bounding box Z dimension in mm")
    volume: Optional[float] = Field(default=None, description="Volume in mm³")
    surface_area: Optional[float] = Field(default=None, description="Surface area in mm²")
    is_valid_solid: bool = Field(default=True, description="Whether the result is a valid solid")


class CandidateResult(BaseModel):
    """Execution result for a single candidate design script."""
    candidate_id: int = Field(description="Candidate index (0-based)")
    strategy_name: str = Field(description="Name of the generation strategy used")
    
    # Execution status
    success: bool = Field(description="Whether the script executed without errors")
    error_message: Optional[str] = Field(default=None, description="Error message if execution failed")
    execution_time_seconds: float = Field(default=0.0, description="Script execution time")
    
    # Script content
    script: str = Field(description="The generated CadQuery Python script")
    explanation: str = Field(default="", description="Generator's self-explanation of the approach")
    
    # Geometry results (populated if execution succeeded)
    geometry_stats: Optional[GeometryStats] = Field(
        default=None, 
        description="Geometry statistics from the executed model"
    )
    
    # File paths (populated after export)
    step_file: Optional[str] = Field(default=None, description="Path to exported STEP file")
    stl_file: Optional[str] = Field(default=None, description="Path to exported STL file")
    preview_file: Optional[str] = Field(default=None, description="Path to rendered preview image")


class CandidateScore(BaseModel):
    """Evaluator's score and assessment for a single candidate."""
    candidate_id: int = Field(description="Which candidate this score applies to")
    
    # Scoring dimensions (0-10 scale)
    execution_score: float = Field(description="Did the script run successfully? (0 or 10)")
    geometry_score: float = Field(description="How valid and complete is the geometry? (0-10)")
    constraint_score: float = Field(description="How well does it meet the design constraints? (0-10)")
    manufacturability_score: float = Field(description="How manufacturable is the design? (0-10)")
    overall_score: float = Field(description="Weighted overall score (0-10)")
    
    # Qualitative assessment
    strengths: list[str] = Field(default_factory=list, description="Key strengths of this candidate")
    weaknesses: list[str] = Field(default_factory=list, description="Key weaknesses of this candidate")


class EvaluationReport(BaseModel):
    """Comparative evaluation report across all candidate designs.
    
    Produced by the Evaluator agent after analyzing all execution results.
    """
    iteration: int = Field(description="Current iteration number (1-based)")
    
    # Per-candidate scores
    candidate_scores: list[CandidateScore] = Field(
        description="Individual scores and assessments for each candidate"
    )
    
    # Convergence assessment
    is_converged: bool = Field(
        description="Whether at least one candidate fully meets all requirements"
    )
    best_candidate_id: int = Field(
        description="ID of the best-performing candidate"
    )
    
    # Comparative analysis
    comparative_summary: str = Field(
        description="Brief narrative comparing all candidates' approaches and results"
    )
    key_issues: list[str] = Field(
        default_factory=list,
        description="Critical issues that need to be addressed in the next iteration"
    )
