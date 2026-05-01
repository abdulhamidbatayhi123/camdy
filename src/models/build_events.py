"""Camdy v2 — Build event protocol (the hologram viewport contract).

Every event flowing over the WebSocket between server and frontend is one of
the variants defined here. Two families of events:

  1. ConversationEvents — orchestrator-level UI signals (questions, plans,
     reasoning, action chips, errors). These keep the chat sidebar alive.

  2. BuildEvents — per-operation streaming events emitted during the CAD/CAM
     build phase. These drive the hologram viewport. The frontend consumes
     them in order and incrementally rebuilds geometry.

Naming convention: the stringly-typed `event_type` on the wire matches the
class's `event_type` literal. The frontend switches on that value.

See CAMDY_V2_BLUEPRINT.md §5 ("Hologram Build Visualization") for the visual
behavior driven by these events.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, Field


# ============================================================================
# Conversation-level events (left sidebar / chat)
# ============================================================================


class ReasoningEvent(BaseModel):
    """Streamed orchestrator reasoning (the muted footer line)."""
    event_type: Literal["reasoning"] = "reasoning"
    content: str
    agent: str = Field(default="orchestrator")


class QuestionEvent(BaseModel):
    """Single-question prompt shown to user."""
    event_type: Literal["question"] = "question"
    question_text: str
    suggestions: list[str] = Field(
        default_factory=list,
        description="Action chip labels"
    )
    multi_select: bool = Field(default=False)
    is_complete: bool = Field(default=False)


class PlanProposedEvent(BaseModel):
    """Initial DesignPlan ready for user review.

    Carries the full plan so the UI can render the plan card from one event.
    """
    event_type: Literal["plan_proposed"] = "plan_proposed"
    plan: dict[str, Any] = Field(description="DesignPlan.model_dump()")


class PlanPatchedEvent(BaseModel):
    """Plan was edited (by either user or agent). Carries the new revision."""
    event_type: Literal["plan_patched"] = "plan_patched"
    plan: dict[str, Any]
    patches_applied: int = Field(default=0)


class PlanLockedEvent(BaseModel):
    """User clicked 'Build it'. Build phase begins next."""
    event_type: Literal["plan_locked"] = "plan_locked"
    plan_id: str


# ============================================================================
# Build-phase events (right viewport / hologram)
# ============================================================================


class BuildStartedEvent(BaseModel):
    """Build phase begins. Frontend transitions to Act 3 layout."""
    event_type: Literal["build_started"] = "build_started"
    plan_id: str
    candidate_count: int = Field(
        default=1,
        description="How many parallel candidates will run"
    )
    estimated_op_count: int = Field(
        default=0,
        description="Hint for frontend progress UI"
    )


class CandidateStartedEvent(BaseModel):
    """A single CAD candidate began executing."""
    event_type: Literal["candidate_started"] = "candidate_started"
    candidate_id: str
    strategy: str = Field(description="e.g. 'parametric_revolve' / 'sketch_extrude'")


class FeatureOpEvent(BaseModel):
    """One CAD operation rendered as part of the hologram build.

    The frontend draws a sketch outline first (the `profile` if present),
    then materializes the new GLB on top of the running build.

    The `preview_glb_url` points to a tiny Draco-compressed mesh containing
    the geometry up to AND INCLUDING this operation. Sizes are typically
    5-50KB. The viewport keeps a stack so it can scrub backwards.

    See blueprint §5.1 for the protocol, §5.2 for the visual phases.
    """
    event_type: Literal["feature_op"] = "feature_op"

    op_id: str = Field(description="Matches DesignPlan.cad_operations[].op_id")
    op_index: int = Field(ge=0, description="Sequence number, 0-based")
    op_type: Literal[
        "sketch", "extrude", "revolve", "loft", "sweep",
        "fillet", "chamfer", "shell",
        "bool_union", "bool_subtract", "bool_intersect",
        "pattern_circular", "pattern_linear",
        "hole", "thread", "boss"
    ] = Field(description="High-level op kind, drives frontend animation")

    title: str = Field(description="Label shown in timeline, e.g. 'Bore central hole'")

    # Optional preview profile for the sketch phase animation. Coordinates are
    # 2D in the operation's local sketch plane, in millimeters.
    profile: Optional[list[list[float]]] = Field(
        default=None,
        description="Optional polyline points for sketch-phase glow animation"
    )

    # Where the incremental geometry lives.
    preview_glb_url: Optional[str] = Field(
        default=None,
        description="Path served by FastAPI under /runs/{run_id}/{op_id}.glb"
    )
    preview_glb_b64: Optional[str] = Field(
        default=None,
        description="Inline GLB (base64) for tiny ops that don't warrant a file"
    )

    # Animation hints
    duration_target_ms: int = Field(default=380, ge=80, le=2000)
    camera_focus_bbox: Optional[list[float]] = Field(
        default=None,
        description="[xmin, ymin, zmin, xmax, ymax, zmax] for camera pan target"
    )

    # Provenance
    candidate_id: Optional[str] = None
    skill_key: Optional[str] = None
    timestamp: datetime = Field(default_factory=datetime.now)


class OpCompleteEvent(BaseModel):
    """Single op finished animating server-side. Frontend can release locks."""
    event_type: Literal["op_complete"] = "op_complete"
    op_id: str
    success: bool = True
    notes: Optional[str] = None


class CandidateCompleteEvent(BaseModel):
    """One CAD candidate finished. Carries thumbnail + metrics for the picker."""
    event_type: Literal["candidate_complete"] = "candidate_complete"
    candidate_id: str
    success: bool
    thumbnail_b64: Optional[str] = Field(
        default=None, description="Small PNG preview"
    )
    metrics: dict[str, Any] = Field(
        default_factory=dict,
        description="bbox, mass_g, op_count, validation_score, etc."
    )


class BuildCompleteEvent(BaseModel):
    """All candidates finished + winner selected. Frontend collapses plan card back in."""
    event_type: Literal["build_complete"] = "build_complete"
    winner_candidate_id: str
    artifacts: dict[str, str] = Field(
        default_factory=dict,
        description="{'step': '/runs/abc/final.step', 'stl': '...', 'glb': '...'}"
    )
    summary: str = Field(default="")


# ============================================================================
# CAM-phase events
# ============================================================================


class CAMStepEvent(BaseModel):
    """A CAM step started or finished. Drives the right-rail timeline."""
    event_type: Literal["cam_step"] = "cam_step"
    step_id: str
    title: str
    phase: Literal["started", "completed", "failed"]
    toolpath_glb_url: Optional[str] = Field(
        default=None,
        description="Optional toolpath sweep mesh for the viewport overlay"
    )
    estimated_seconds: Optional[float] = None


class GCodeReadyEvent(BaseModel):
    """G-code post-processed and ready to download."""
    event_type: Literal["gcode_ready"] = "gcode_ready"
    gcode_url: str
    post_processor: str
    estimated_minutes: float
    line_count: int


# ============================================================================
# Verification + completion + error
# ============================================================================


class VerificationEvent(BaseModel):
    """VerifierAgent reported in. Used to drive the right-rail check."""
    event_type: Literal["verification"] = "verification"
    passed: bool
    issues: list[str] = Field(default_factory=list)
    score: float = Field(default=0.0, ge=0.0, le=1.0)
    visual_score: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class CompleteEvent(BaseModel):
    """Whole run finished. Frontend swaps to summary card with downloads."""
    event_type: Literal["complete"] = "complete"
    plan_id: str
    artifacts: dict[str, str] = Field(default_factory=dict)
    duration_seconds: float = 0.0


class ErrorEvent(BaseModel):
    """Recoverable or fatal error. UI shows toast or modal accordingly."""
    event_type: Literal["error"] = "error"
    code: str
    message: str
    fatal: bool = False
    suggested_action: Optional[str] = None


# ============================================================================
# Discriminated union for parsing inbound (shouldn't happen often) + outbound
# ============================================================================


CamdyEvent = Union[
    ReasoningEvent,
    QuestionEvent,
    PlanProposedEvent,
    PlanPatchedEvent,
    PlanLockedEvent,
    BuildStartedEvent,
    CandidateStartedEvent,
    FeatureOpEvent,
    OpCompleteEvent,
    CandidateCompleteEvent,
    BuildCompleteEvent,
    CAMStepEvent,
    GCodeReadyEvent,
    VerificationEvent,
    CompleteEvent,
    ErrorEvent,
]


def serialize_event(event: BaseModel) -> dict[str, Any]:
    """Serialize an event for the WebSocket wire format.

    Frontend expects {event_type: str, payload: {...}} envelope.
    """
    body = event.model_dump(mode="json", exclude_none=True)
    event_type = body.pop("event_type")
    return {"event_type": event_type, "payload": body}
