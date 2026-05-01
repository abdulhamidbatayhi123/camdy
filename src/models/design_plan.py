"""Camdy v2 — DesignPlan model and PlanPatch protocol.

The DesignPlan is the editable contract between the user and the agents.
After IntentAgent parses the brief, PlanAgent drafts a DesignPlan; the user
sees it as a card in the UI and edits it (chip-edits, drag-reorder, add/remove
operations). When the user approves, the plan is locked and execution begins.

Every user edit comes back as a PlanPatch — a JSON-Patch flavored operation
list so the agents can react incrementally instead of re-planning from scratch.

Stays in lock-step with `flow_skill.DesignBriefStrict` upstream and with the
`build_events.FeatureOp` schema downstream.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator


# ============================================================================
# Persona / Rigor profile
# ============================================================================


class RigorProfile(str, Enum):
    """Persona-aware rigor knob. Controls tolerances, CAM depth, explanation style.

    See CAMDY_V2_BLUEPRINT.md §1.3.
    """
    TUTOR = "tutor"           # student / homework
    MAKER = "maker"           # hobbyist / 3D-print first
    ENGINEER = "engineer"     # production part
    CAM_ONLY = "cam_only"     # uploaded STEP, only toolpaths needed


class EntryMode(str, Enum):
    """Which stages the orchestrator runs.

    See CAMDY_V2_BLUEPRINT.md §1.2.
    """
    DESIGN = "design"           # intent → plan → CAD → CAM
    MANUFACTURE = "manufacture" # intent → plan → CAM only (CAD uploaded)
    TUTOR = "tutor"             # intent → plan with explanations → CAD


# ============================================================================
# Plan body — chip-editable fields
# ============================================================================


class MaterialChoice(BaseModel):
    """User-editable material chip.

    `display_name` is what the chip shows. Engineering values come from a
    materials library keyed on `key`; we only carry them here so the agent
    has them in context.
    """
    key: str = Field(description="Library key, e.g. 'al_6061_t6'")
    display_name: str = Field(description="Chip label, e.g. 'Aluminum 6061-T6'")
    yield_strength_mpa: Optional[float] = None
    density_g_cm3: Optional[float] = None
    machinability_rating: Optional[float] = Field(
        default=None, ge=0.0, le=1.0,
        description="0.0 (very hard) to 1.0 (very easy)"
    )


class DimensionEnvelope(BaseModel):
    """Bounding-box envelope the part must fit inside."""
    max_length_mm: float = Field(gt=0)
    max_width_mm: float = Field(gt=0)
    max_height_mm: float = Field(gt=0)
    min_wall_thickness_mm: Optional[float] = Field(default=None, gt=0)
    max_weight_kg: Optional[float] = Field(default=None, gt=0)


class ToleranceSpec(BaseModel):
    """Default tolerance + named overrides per feature."""
    default_mm: float = Field(default=0.1, gt=0)
    overrides: dict[str, float] = Field(
        default_factory=dict,
        description="Map of feature name → tolerance in mm"
    )


class ProcessRecommendation(BaseModel):
    """The recommended manufacturing process. Editable chip on the plan card."""
    method: Literal[
        "cnc_3axis", "cnc_5axis_experimental",
        "fdm", "sla", "sls", "lathe", "laser_cut", "waterjet"
    ] = Field(description="Manufacturing method")
    machine_key: Optional[str] = Field(
        default=None,
        description="Library key for a specific machine in the catalog"
    )
    rationale: str = Field(
        default="",
        description="Why this method was chosen (shown to user, also fed back to PlanAgent)"
    )
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)


# ============================================================================
# CAD operations — the ordered op list the user can drag/edit
# ============================================================================


class CADOperation(BaseModel):
    """A single CAD operation in the plan.

    These are *plan-level* operations — high-level intent like
    'sketch tooth profile' or 'bore central hole'. They map to one or more
    `FeatureOp` events at execution time. The skill named in `skill_key`
    knows how to expand the operation into BRep ops + CadQuery code.
    """
    op_id: str = Field(description="Stable id, e.g. 'op_03'")
    title: str = Field(description="Human-readable label for the chip")
    skill_key: str = Field(
        description="Name of the skill that expands this op, e.g. 'gear.spur'"
    )
    params: dict[str, Any] = Field(
        default_factory=dict,
        description="Parameters passed to the skill (chip-editable)"
    )
    notes: str = Field(default="")
    enabled: bool = Field(default=True)


# ============================================================================
# CAM strategy — collapsible section on the plan card
# ============================================================================


class CAMStep(BaseModel):
    """A single CAM step in the strategy."""
    step_id: str = Field(description="Stable id, e.g. 'cam_02'")
    title: str = Field(description="e.g. 'Adaptive clear pocket'")
    skill_key: str = Field(
        description="CAM skill key, e.g. 'cam.adaptive_clear'"
    )
    tool_key: str = Field(
        description="Tool from library, e.g. 'em_flat_6mm_2fl'"
    )
    params: dict[str, Any] = Field(default_factory=dict)
    enabled: bool = Field(default=True)


class CAMStrategy(BaseModel):
    """Ordered list of CAM steps + global CAM context."""
    machine_key: Optional[str] = Field(
        default=None,
        description="Target machine library key. If None, falls back to ProcessRecommendation.machine_key."
    )
    stock_dimensions_mm: Optional[tuple[float, float, float]] = Field(
        default=None,
        description="(L, W, H) of stock material; for additive may be empty."
    )
    steps: list[CAMStep] = Field(default_factory=list)
    post_processor: str = Field(
        default="grbl",
        description="G-code dialect: grbl | mach3 | linuxcnc | marlin | bambu_gcode"
    )


# ============================================================================
# The DesignPlan itself
# ============================================================================


class DesignPlan(BaseModel):
    """The editable contract between user and agents.

    Authored by PlanAgent from a DesignBriefStrict, displayed in the UI as
    a card, edited by the user via PlanPatch operations, then locked and
    handed to the build subagents.

    Fields ordered roughly as they appear on the plan card.
    """
    plan_id: str = Field(description="e.g. 'plan_01' — increments per revision")
    revision: int = Field(default=1, ge=1)

    # Identity
    part_name: str
    part_type: str = Field(description="e.g. 'gear', 'bracket', 'enclosure'")
    description: str = Field(default="")

    # Profile knobs
    rigor: RigorProfile = Field(default=RigorProfile.MAKER)
    entry_mode: EntryMode = Field(default=EntryMode.DESIGN)

    # Chip-editable engineering body
    material: MaterialChoice
    dimensions: DimensionEnvelope
    tolerance: ToleranceSpec = Field(default_factory=ToleranceSpec)
    process: ProcessRecommendation

    # The op lists
    cad_operations: list[CADOperation] = Field(default_factory=list)
    cam_strategy: Optional[CAMStrategy] = None

    # Lifecycle
    is_locked: bool = Field(
        default=False,
        description="True after user clicks 'Build it'. Build subagents only run on locked plans."
    )
    locked_at: Optional[datetime] = None

    # Free-form notes — agents and user can both add
    notes: list[str] = Field(default_factory=list)

    # Provenance
    drafted_by: str = Field(default="plan_agent")
    drafted_at: datetime = Field(default_factory=datetime.now)
    last_edited_at: datetime = Field(default_factory=datetime.now)

    # Token-saving compact view: when serialized for inter-agent payloads,
    # use .summary() instead of .model_dump() to drop notes/timestamps/etc.

    def summary(self) -> dict[str, Any]:
        """Compact form for inter-agent payloads (saves tokens)."""
        return {
            "plan_id": self.plan_id,
            "rev": self.revision,
            "part": f"{self.part_name} ({self.part_type})",
            "rigor": self.rigor.value,
            "mode": self.entry_mode.value,
            "material": self.material.display_name,
            "envelope_mm": [
                self.dimensions.max_length_mm,
                self.dimensions.max_width_mm,
                self.dimensions.max_height_mm,
            ],
            "tolerance_mm": self.tolerance.default_mm,
            "process": self.process.method,
            "cad_ops": [
                {"id": o.op_id, "skill": o.skill_key, "title": o.title}
                for o in self.cad_operations if o.enabled
            ],
            "cam_steps": (
                [
                    {"id": s.step_id, "skill": s.skill_key, "tool": s.tool_key}
                    for s in self.cam_strategy.steps if s.enabled
                ] if self.cam_strategy else []
            ),
            "locked": self.is_locked,
        }


# ============================================================================
# PlanPatch — JSON-Patch-flavored update operations
# ============================================================================

# We support a deliberately small subset of JSON-Patch verbs. Each verb
# targets a path inside the DesignPlan tree.

PatchOp = Literal[
    "set",            # set a scalar / object value at path
    "add_cad_op",     # insert a CADOperation at op_index (default: end)
    "remove_cad_op",  # remove the CADOperation at op_id
    "reorder_cad",    # move op_id to new index
    "add_cam_step",
    "remove_cam_step",
    "reorder_cam",
    "lock",           # mark is_locked=true (build can begin)
    "unlock",         # mark is_locked=false (return to editing)
]


class PlanPatch(BaseModel):
    """A single edit applied to the DesignPlan.

    Sent by the UI when the user changes a chip, drags an op, or clicks
    'Build it'. Multiple patches can be batched in one WS message.
    """
    op: PatchOp
    path: Optional[str] = Field(
        default=None,
        description="Dotted path inside the plan, e.g. 'material' or 'dimensions.max_length_mm'"
    )
    value: Any = None
    op_id: Optional[str] = Field(
        default=None,
        description="For add/remove/reorder operations — the targeted CAD op id"
    )
    step_id: Optional[str] = Field(
        default=None,
        description="For CAM add/remove/reorder operations"
    )
    new_index: Optional[int] = Field(
        default=None, ge=0,
        description="Target index for reorder operations"
    )

    @field_validator("op")
    @classmethod
    def _validate_required_fields(cls, v: PatchOp) -> PatchOp:
        # We rely on path/op_id/step_id/new_index being set by the frontend
        # per-verb. Server-side, the patch applier validates fully.
        return v


class PlanPatchBatch(BaseModel):
    """A batch of patches applied atomically. UI sends these on user actions."""
    plan_id: str
    patches: list[PlanPatch]
    sent_at: datetime = Field(default_factory=datetime.now)


# ============================================================================
# Helpers — apply patches to a plan
# ============================================================================


def apply_patch(plan: DesignPlan, patch: PlanPatch) -> DesignPlan:
    """Apply one PlanPatch to a DesignPlan, returning a new DesignPlan.

    Raises ValueError on malformed patches. Callers should catch and surface
    to the UI as a non-fatal toast.
    """
    data = plan.model_dump()

    if patch.op == "set":
        if not patch.path:
            raise ValueError("'set' patch requires path")
        _set_path(data, patch.path, patch.value)

    elif patch.op == "add_cad_op":
        if not isinstance(patch.value, dict):
            raise ValueError("'add_cad_op' patch requires a CADOperation dict in value")
        idx = patch.new_index if patch.new_index is not None else len(data["cad_operations"])
        data["cad_operations"].insert(idx, patch.value)

    elif patch.op == "remove_cad_op":
        if not patch.op_id:
            raise ValueError("'remove_cad_op' patch requires op_id")
        data["cad_operations"] = [
            o for o in data["cad_operations"] if o["op_id"] != patch.op_id
        ]

    elif patch.op == "reorder_cad":
        if not patch.op_id or patch.new_index is None:
            raise ValueError("'reorder_cad' patch requires op_id and new_index")
        ops = data["cad_operations"]
        target = next((o for o in ops if o["op_id"] == patch.op_id), None)
        if target is None:
            raise ValueError(f"Cannot reorder unknown op_id={patch.op_id}")
        ops.remove(target)
        ops.insert(min(patch.new_index, len(ops)), target)

    elif patch.op == "add_cam_step":
        if not isinstance(patch.value, dict):
            raise ValueError("'add_cam_step' patch requires a CAMStep dict in value")
        if data.get("cam_strategy") is None:
            raise ValueError("Plan has no cam_strategy yet — set one before adding steps")
        steps = data["cam_strategy"]["steps"]
        idx = patch.new_index if patch.new_index is not None else len(steps)
        steps.insert(idx, patch.value)

    elif patch.op == "remove_cam_step":
        if not patch.step_id or data.get("cam_strategy") is None:
            raise ValueError("'remove_cam_step' patch requires step_id and a cam_strategy")
        data["cam_strategy"]["steps"] = [
            s for s in data["cam_strategy"]["steps"] if s["step_id"] != patch.step_id
        ]

    elif patch.op == "reorder_cam":
        if not patch.step_id or patch.new_index is None or data.get("cam_strategy") is None:
            raise ValueError("'reorder_cam' patch requires step_id, new_index, and a cam_strategy")
        steps = data["cam_strategy"]["steps"]
        target = next((s for s in steps if s["step_id"] == patch.step_id), None)
        if target is None:
            raise ValueError(f"Cannot reorder unknown step_id={patch.step_id}")
        steps.remove(target)
        steps.insert(min(patch.new_index, len(steps)), target)

    elif patch.op == "lock":
        data["is_locked"] = True
        data["locked_at"] = datetime.now().isoformat()

    elif patch.op == "unlock":
        data["is_locked"] = False
        data["locked_at"] = None

    else:
        raise ValueError(f"Unknown patch op: {patch.op}")

    data["last_edited_at"] = datetime.now().isoformat()
    data["revision"] = data.get("revision", 1) + 1
    return DesignPlan(**data)


def apply_patch_batch(plan: DesignPlan, batch: PlanPatchBatch) -> DesignPlan:
    """Apply a batch of patches atomically.

    Either all patches apply cleanly or the original plan is returned unchanged
    (along with the raised exception, for the caller to surface).
    """
    if batch.plan_id != plan.plan_id:
        raise ValueError(
            f"Patch batch plan_id={batch.plan_id} does not match plan_id={plan.plan_id}"
        )
    current = plan
    for patch in batch.patches:
        current = apply_patch(current, patch)
    return current


def _set_path(data: dict[str, Any], path: str, value: Any) -> None:
    """Set `data[a][b][c] = value` for path 'a.b.c'. Mutates in place."""
    parts = path.split(".")
    cursor: Any = data
    for part in parts[:-1]:
        if part not in cursor:
            raise ValueError(f"Path segment '{part}' missing from plan at '{path}'")
        cursor = cursor[part]
    cursor[parts[-1]] = value
