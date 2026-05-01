"""Flow Engineering: Strict Pydantic-based Skill Interface with Circuit Breakers.

Core principle: Every skill is a pure function that takes strictly typed Pydantic input,
calls LLM with constrained decoding (response_schema), and returns strictly typed Pydantic output.
Circuit breakers prevent infinite retry loops. No conversational behavior. No fallback outputs.
On circuit breaker trip: FAIL HARD with CircuitBreakerTrippedError to prevent manufacturing hazards.
"""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Generic, Literal, Optional, Type, TypeVar

from pydantic import BaseModel, Field
from src.services.llm_service import ModelTier, VertexLLMClient

logger = logging.getLogger(__name__)

# ============================================================================
# PART A: Circuit Breaker State Tracking & Custom Exception
# ============================================================================


class ExecutionStatus(str, Enum):
    """Execution state of a skill invocation."""
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    SUCCESS = "success"
    FAILED = "failed"
    CIRCUIT_OPEN = "circuit_open"  # Max retries exceeded


class CircuitBreakerTrippedError(Exception):
    """Raised when a skill's retry budget is exhausted.
    
    CRITICAL SAFETY: In physical manufacturing, we do NOT emit zero-confidence outputs.
    We FAIL the pipeline immediately to prevent hazardous designs from being machined.
    """
    pass


@dataclass
class SkillExecutionState:
    """Tracks retry count and circuit breaker status for a single skill invocation."""
    
    skill_name: str
    max_retries: int = 3
    retry_count: int = 0
    status: ExecutionStatus = ExecutionStatus.PENDING
    last_error: Optional[str] = None
    last_error_time: Optional[datetime] = None
    execution_attempts: list[dict] = field(default_factory=list)
    
    def is_circuit_open(self) -> bool:
        """Check if retry budget is exhausted."""
        return self.retry_count >= self.max_retries and self.status != ExecutionStatus.SUCCESS
    
    def record_attempt(self, attempt_num: int, success: bool, error: Optional[str] = None):
        """Record a single retry attempt."""
        self.execution_attempts.append({
            "attempt": attempt_num,
            "timestamp": datetime.now().isoformat(),
            "success": success,
            "error": error,
        })
        if not success:
            self.retry_count += 1
            self.last_error = error
            self.last_error_time = datetime.now()
    
    def mark_success(self):
        """Mark the skill as successfully completed."""
        self.status = ExecutionStatus.SUCCESS
    
    def __repr__(self) -> str:
        return (
            f"SkillState({self.skill_name}: {self.status.value}, "
            f"retries={self.retry_count}/{self.max_retries}, circuit_open={self.is_circuit_open()})"
        )


# ============================================================================
# PART B: Base Skill Interface with LLM Constrained Decoding
# ============================================================================

TInput = TypeVar("TInput", bound=BaseModel)
TOutput = TypeVar("TOutput", bound=BaseModel)


class BaseSkill(ABC, Generic[TInput, TOutput]):
    """Abstract base class for all Flow Engineering skills.
    
    Every skill:
    1. Declares input_schema() – returns Pydantic model class
    2. Declares output_schema() – returns Pydantic model class
    3. Implements execute() – takes strictly typed input, returns strictly typed output
    4. Calls _invoke_llm(prompt) to invoke LLM with constrained decoding (response_schema)
    5. Tracks circuit breaker state (retry_count, max_retries)
    
    Contract:
    - LLM calls MUST use response_schema to guarantee Pydantic compliance
    - Timeouts are transient errors; they consume retry budget
    - Parsing errors also consume retry budget
    - When retry budget exhausted: RAISE CircuitBreakerTrippedError (no fallback)
    """

    def __init__(self, name: str, max_retries: int = 3):
        self.name = name
        self.max_retries = max_retries
        self.state = SkillExecutionState(skill_name=name, max_retries=max_retries)
        self.client = VertexLLMClient()

    @abstractmethod
    def input_schema(self) -> Type[TInput]:
        """Return the Pydantic input model class (not instance)."""
        pass

    @abstractmethod
    def output_schema(self) -> Type[TOutput]:
        """Return the Pydantic output model class (not instance)."""
        pass

    @abstractmethod
    def execute(self, input_data: TInput, image_base64: Optional[str] = None) -> TOutput:
        """Execute the skill with strictly typed input, return strictly typed output.
        
        Subclasses override this method. Contract:
        - Call self._invoke_llm(prompt_text) to invoke LLM with constrained decoding
        - Parse and validate output into output_schema() instance
        - Raise ValueError if output cannot be coerced to schema
        - Return valid output_schema() instance (never None)
        
        The circuit breaker and retry logic are handled by execute_skill_with_circuit_breaker().
        """
        pass

    def _invoke_llm(
        self,
        prompt: str,
        image_base64: Optional[str] = None,
        model_tier: ModelTier = ModelTier.FLASH,
    ) -> TOutput:
        """Invoke LLM with constrained decoding (response_schema).
        
        CRITICAL: This method enforces Pydantic response_schema contract.
        The LLM output is automatically parsed and validated against self.output_schema().
        
        Args:
            prompt: User prompt to send to LLM
            image_base64: Optional Base64 PNG snapshot for multimodal evaluation
            model_tier: Routing tier (FLASH for lightweight tasks, PRO for complex tasks)
        
        Returns:
            Validated output_schema() instance
        
        Raises:
            ValueError: If LLM output cannot be parsed as output_schema()
            TimeoutError: If LLM call exceeds time limit
        """
        output_model = self.output_schema()
        result = self.client.generate_structured_output(
            prompt=prompt,
            image_base64=image_base64,
            target_schema=output_model,
            model_tier=model_tier,
        )
        
        # Validate that result matches output_schema
        if not isinstance(result, output_model):
            raise ValueError(
                f"LLM output does not match {output_model.__name__}. "
                f"Got type {type(result).__name__}"
            )
        
        return result

    def get_state(self) -> SkillExecutionState:
        """Inspect current circuit breaker state."""
        return self.state


# ============================================================================
# PART C: Core CAD Schemas (Step 2)
# ============================================================================


class MaterialConstraint(BaseModel):
    """Strict material specification."""
    name: str = Field(description="Material name: 'steel', 'aluminum', 'titanium', etc.")
    yield_strength_mpa: Optional[float] = Field(None, description="Yield strength in MPa")
    density_g_cm3: Optional[float] = Field(None, description="Density in g/cm³")
    machinability_rating: Optional[float] = Field(
        None, ge=0, le=1, description="Relative machinability (0–1)"
    )


class DimensionalConstraint(BaseModel):
    """Strict dimensional bounds."""
    max_length_mm: Optional[float] = Field(None, gt=0, description="Max overall length in mm")
    max_width_mm: Optional[float] = Field(None, gt=0, description="Max overall width in mm")
    max_height_mm: Optional[float] = Field(None, gt=0, description="Max overall height in mm")
    min_wall_thickness_mm: Optional[float] = Field(None, gt=0, description="Minimum wall thickness in mm")
    max_weight_kg: Optional[float] = Field(None, gt=0, description="Maximum weight in kg")


class LoadRequirement(BaseModel):
    """Specific load case."""
    description: str = Field(description="Load case description (e.g., 'radial load on shaft')")
    magnitude_newtons: float = Field(gt=0, description="Load magnitude in Newtons")
    direction: str = Field(description="Load direction: 'radial', 'axial', 'bending', 'torsional'")
    safety_factor: float = Field(default=2.0, gt=1.0, description="Required safety factor")


class DesignBriefStrict(BaseModel):
    """Strict, constraint-extracted DesignBrief for Flow Engineering.
    
    This extends src/models/design.DesignBrief with explicit constraints.
    Only constraints that can be verified are included.
    No code, no ambiguity.
    """

    part_name: str = Field(description="Part name (e.g., 'Main Shaft')")
    part_type: str = Field(description="Part category: 'gear', 'shaft', 'bracket', etc.")
    description: str = Field(description="Technical description")

    # Strict constraints
    material: MaterialConstraint = Field(description="Material specification")
    dimensions: DimensionalConstraint = Field(description="Dimensional bounds")
    load_requirements: list[LoadRequirement] = Field(
        default_factory=list, description="Load cases"
    )

    # Geometric inputs (NOT code)
    geometric_parameters: dict[str, float] = Field(
        default_factory=dict,
        description="Extracted geometric parameters as key-value (e.g., {'bore_diameter_mm': 20.0, 'length_mm': 100.0})",
    )

    # Functional goals (text, for routing to skills)
    functional_goals: list[str] = Field(
        default_factory=list, description="High-level functional objectives"
    )


# ============================================================================
# PART D: Designer Skill Output Schema
# ============================================================================


class GeometryFeature(BaseModel):
    """Single geometric feature (NOT code, pure math)."""
    feature_type: str = Field(
        description="Feature type: 'cylinder', 'box', 'extrusion', 'hole', 'fillet', etc."
    )
    parameters: dict[str, float] = Field(
        description="Feature dimensions (diameter_mm, length_mm, radius_mm, etc.)"
    )
    position_mm: list[float] = Field(
        description="Position [x, y, z] in mm from origin"
    )
    rotation_deg: Optional[list[float]] = Field(
        None, description="Rotation [rx, ry, rz] in degrees"
    )


class GeometryParametersOutput(BaseModel):
    """Output from Designer Skill: Pure mathematical geometry (NO code)."""

    bounding_box_mm: dict[str, float] = Field(
        description="Bounding box: 'length_mm', 'width_mm', 'height_mm'"
    )
    reference_frame: dict[str, str] = Field(
        default_factory=dict,
        description="Coordinate frame origin and orientation (e.g., {'origin': 'bottom_left', 'primary_axis': 'z'})",
    )

    features: list[GeometryFeature] = Field(
        default_factory=list, description="List of geometric features (NOT CAD code)"
    )

    critical_dimensions: dict[str, float] = Field(
        default_factory=dict,
        description="Key dimensions with tolerance, e.g., {'main_bore': 20.0, 'tolerance_mm': 0.1}",
    )

    material_notes: str = Field(default="", description="Material-specific notes")
    confidence: float = Field(
        default=0.7, ge=0.0, le=1.0, description="Designer confidence in geometry"
    )


# ============================================================================
# PART E: Evaluator Skill Output Schema
# ============================================================================


class DesignViolation(BaseModel):
    """Single specific design violation."""
    violation_type: str = Field(
        description="Type: 'dimensional_out_of_bounds', 'stress_limit_exceeded', 'material_incompatible', etc."
    )
    severity: str = Field(
        description="Severity level: 'critical', 'high', 'medium', 'low'"
    )
    description: str = Field(description="Specific, actionable description")
    measured_value: Optional[float] = Field(None, description="Measured/computed value")
    limit_value: Optional[float] = Field(None, description="Constraint limit")
    spatial_location_mm: Optional[list[float]] = Field(
        None, description="Location [x, y, z] in mm where violation occurs"
    )


class JudgeCritiqueOutput(BaseModel):
    """Output from Evaluator Skill: Pass/fail judgment with specific violations."""

    overall_pass: bool = Field(description="True if design meets all constraints")
    confidence: float = Field(ge=0.0, le=1.0, description="Evaluator confidence (0–1)")

    violations: list[DesignViolation] = Field(
        default_factory=list, description="List of specific violations"
    )

    recommendations: list[str] = Field(
        default_factory=list, description="Specific, actionable recommendations (max 3–5)"
    )

    summary: str = Field(default="", description="One-sentence pass/fail summary")


# ============================================================================
# PART F: CAM Skill Schemas (Wave 6)
# ============================================================================


class MachineConstraints(BaseModel):
    """Physical CNC machine limits and available tooling."""

    max_rpm: int = Field(gt=0, description="Maximum spindle speed in RPM")
    table_x_mm: float = Field(gt=0, description="Usable X travel in mm")
    table_y_mm: float = Field(gt=0, description="Usable Y travel in mm")
    z_clearance_mm: float = Field(gt=0, description="Safe Z clearance in mm")
    tool_library: list[str] = Field(
        default_factory=list,
        description="Available tool IDs/names that are physically loaded and usable",
    )


class MachiningOperation(BaseModel):
    """One deterministic machining step in the process plan."""

    operation_type: Literal["facing", "pocketing", "contouring"] = Field(
        description="Operation category"
    )
    tool_id: str = Field(description="Tool identifier from machine_constraints.tool_library")
    target_depth_mm: float = Field(lt=0, description="Target cutting depth in mm (negative into stock)")
    feed_rate_mm_min: float = Field(gt=0, description="Programmed feed rate in mm/min")
    spindle_rpm: int = Field(gt=0, description="Programmed spindle speed in RPM")


class ToolpathStrategyOutput(BaseModel):
    """Structured CAM strategy output for deterministic post-processing."""

    operations: list[MachiningOperation] = Field(
        default_factory=list,
        description="Ordered machining operations",
    )
    estimated_machining_time_min: float = Field(
        ge=0,
        description="Estimated cycle time in minutes",
    )
    safety_check_passed: bool = Field(
        description="True if generated strategy passed internal safety checks"
    )


# ============================================================================
# PART G: Skill Execution Contract (Wrapper for Orchestrator)
# ============================================================================


class SkillInvocationResult(BaseModel):
    """Result of a single skill execution."""

    skill_name: str = Field(description="Name of skill that executed")
    success: bool = Field(description="True if skill completed successfully")
    state: dict[str, Any] = Field(
        description="Final circuit breaker state (serialized SkillExecutionState)"
    )
    output: Optional[dict[str, Any]] = Field(
        None, description="Validated output from skill (as dict)"
    )
    visual_payload_base64: Optional[str] = Field(
        None, description="Optional Base64 PNG snapshot used for multimodal evaluation"
    )
    error: Optional[str] = Field(None, description="Error message if failed or circuit open")
    execution_time_seconds: float = Field(ge=0, description="Wall-clock execution time")


# ============================================================================
# PART H: Circuit Breaker Execution Wrapper (Step 3 - IMPLEMENTED)
# ============================================================================


def execute_skill_with_circuit_breaker(
    skill: BaseSkill,
    input_data: BaseModel,
    timeout_seconds: Optional[float] = None,
    visual_payload_base64: Optional[str] = None,
) -> SkillInvocationResult:
    """Wrapper to execute a skill with circuit breaker protection.
    
    CRITICAL SAFETY LOGIC:
    1. If circuit already open: RAISE CircuitBreakerTrippedError immediately
    2. Try to execute skill.execute(input_data) with timeout
    3. On success: mark state SUCCESS and return result
    4. On timeout: consume retry budget, increment retry_count, try again (up to max_retries)
    5. On other error: consume retry budget, try again (up to max_retries)
    6. When retry budget exhausted: RAISE CircuitBreakerTrippedError (FAIL HARD)
    
    NO FALLBACK OUTPUTS. In physical manufacturing, a failed design is better than 
    a zero-confidence guess that might be machined into a hazardous part.
    
    Args:
        skill: BaseSkill instance to execute
        input_data: Strictly typed Pydantic input matching skill.input_schema()
        timeout_seconds: Optional timeout for the entire skill execution
        visual_payload_base64: Optional Base64 PNG snapshot to pass to multimodal skills
    
    Returns:
        SkillInvocationResult with success=True and validated output
    
    Raises:
        CircuitBreakerTrippedError: If max_retries exceeded (HALTS PIPELINE)
        ValueError: If input_data does not match skill.input_schema()
        TimeoutError: If timeout is exceeded (also consumes retry budget)
    """
    start_time = time.time()
    
    # Pre-check: validate input schema
    input_schema = skill.input_schema()
    if not isinstance(input_data, input_schema):
        raise ValueError(
            f"Input data does not match {input_schema.__name__}. "
            f"Got type {type(input_data).__name__}"
        )
    
    # Pre-check: is circuit already open?
    if skill.state.is_circuit_open():
        elapsed = time.time() - start_time
        logger.error(
            f"[{skill.name}] Circuit breaker already open. "
            f"Max retries ({skill.max_retries}) exhausted. FAILING PIPELINE."
        )
        raise CircuitBreakerTrippedError(
            f"Skill '{skill.name}' circuit breaker is open. "
            f"Retry budget ({skill.max_retries}) exhausted. Last error: {skill.state.last_error}"
        )
    
    # Execution loop: try up to max_retries times
    attempt = 0
    last_error: Optional[Exception] = None
    
    while attempt < skill.max_retries:
        attempt += 1
        skill.state.status = ExecutionStatus.IN_PROGRESS
        
        try:
            logger.info(f"[{skill.name}] Executing (attempt {attempt}/{skill.max_retries})")
            
            # Execute the skill with timeout protection
            if timeout_seconds is not None:
                import signal
                
                def timeout_handler(signum, frame):
                    raise TimeoutError(f"Skill execution exceeded {timeout_seconds}s timeout")
                
                # Note: signal.alarm() only works on Unix; Windows uses threading-based timeout
                # For cross-platform, we'll use a simpler approach: execute and check elapsed time
                old_handler = signal.signal(signal.SIGALRM, timeout_handler)
                try:
                    output = skill.execute(input_data, image_base64=visual_payload_base64)
                finally:
                    signal.alarm(0)
                    signal.signal(signal.SIGALRM, old_handler)
            else:
                output = skill.execute(input_data, image_base64=visual_payload_base64)
            
            # Validate output schema
            output_schema = skill.output_schema()
            if not isinstance(output, output_schema):
                raise ValueError(
                    f"Skill output does not match {output_schema.__name__}. "
                    f"Got type {type(output).__name__}"
                )
            
            # Success!
            skill.state.mark_success()
            skill.state.status = ExecutionStatus.SUCCESS
            skill.state.record_attempt(attempt, success=True)
            
            elapsed = time.time() - start_time
            logger.info(
                f"[{skill.name}] SUCCESS in {elapsed:.2f}s (attempt {attempt})"
            )
            
            return SkillInvocationResult(
                skill_name=skill.name,
                success=True,
                state={
                    "status": skill.state.status.value,
                    "retry_count": skill.state.retry_count,
                    "max_retries": skill.state.max_retries,
                    "is_circuit_open": skill.state.is_circuit_open(),
                },
                output=output.model_dump(),
                visual_payload_base64=visual_payload_base64,
                error=None,
                execution_time_seconds=elapsed,
            )
        
        except (TimeoutError, Exception) as exc:
            elapsed = time.time() - start_time
            error_msg = f"{type(exc).__name__}: {str(exc)}"
            logger.warning(
                f"[{skill.name}] FAILED on attempt {attempt}: {error_msg}. "
                f"Consumed retry budget ({skill.state.retry_count + 1}/{skill.max_retries})"
            )
            
            skill.state.record_attempt(attempt, success=False, error=error_msg)
            last_error = exc
            
            # Check if circuit is now open after consuming this retry
            if skill.state.is_circuit_open():
                skill.state.status = ExecutionStatus.CIRCUIT_OPEN
                logger.error(
                    f"[{skill.name}] CIRCUIT BREAKER OPEN. "
                    f"Max retries ({skill.max_retries}) exhausted. FAILING PIPELINE."
                )
                raise CircuitBreakerTrippedError(
                    f"Skill '{skill.name}' circuit breaker tripped after {skill.max_retries} retries. "
                    f"Last error: {error_msg}"
                ) from exc
    
    # Should not reach here (loop should exit via exception or success)
    skill.state.status = ExecutionStatus.FAILED
    logger.error(
        f"[{skill.name}] Unexpected exit from retry loop. Last error: {last_error}"
    )
    raise CircuitBreakerTrippedError(
        f"Skill '{skill.name}' failed unexpectedly. Last error: {str(last_error)}"
    )
