"""Camdy Engine — FastAPI server (v2 protocol)."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from src.agents.architect import ArchitectAgent
from src.agents.evaluator import QualityAgent
from src.agents.orchestrator import OrchestratorAgent
from src.agents.specialist import ManufacturingAgent
from src.models.build_events import ErrorEvent, serialize_event
from src.models.design_plan import (
    DesignPlan,
    EntryMode,
    PlanPatch,
    PlanPatchBatch,
    RigorProfile,
)
from src.models.manifest import SessionManifest


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(title="Camdy Engine", version="2.0.0")

# CORS — keep permissive for the v1 demo. Tighten via the
# CAMDY_ALLOWED_ORIGINS env var (comma-separated) when going to production
# with a split frontend deploy (GitHub Pages → Cloud Run).
import os as _os

_allowed = _os.environ.get("CAMDY_ALLOWED_ORIGINS", "*")
_allowed_origins = (
    ["*"] if _allowed.strip() == "*" else [o.strip() for o in _allowed.split(",") if o.strip()]
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

manifests: Dict[str, SessionManifest] = {}
plans: Dict[str, DesignPlan] = {}


class ConversationInitInput(BaseModel):
    initial_context: Optional[str] = None
    image_base64: Optional[str] = None


@app.post("/api/conversation/init")
async def init_session(request: ConversationInitInput) -> Dict[str, Any]:
    session_id = f"sess_{uuid.uuid4().hex[:8]}"
    manifest = SessionManifest(
        session_id=session_id,
        run_id=f"run_{uuid.uuid4().hex[:8]}",
        current_intent=request.initial_context or "New Design Task",
    )
    manifests[session_id] = manifest

    if request.image_base64:
        orchestrator = OrchestratorAgent()
        vision_data = {
            "part_type": "mechanical_component",
            "key_features": ["cylindrical", "internal_threading"],
            "estimated_dimensions": {"diameter": 20.0, "height": 40.0},
            "confidence": 0.95,
        }
        orchestrator.anchor_vision(manifest, vision_data)

    return {"session_id": session_id, "manifest": manifest.model_dump(mode="json")}


@app.websocket("/ws/conversation/{session_id}")
async def ws_orchestrator(websocket: WebSocket, session_id: str) -> None:
    await websocket.accept()
    manifest = manifests.get(session_id)
    if not manifest:
        await websocket.close()
        return

    orchestrator = OrchestratorAgent()
    orchestrator.set_websocket(websocket)

    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type", "answer")
            payload = data.get("payload", {})

            try:
                await _handle_ws_message(
                    msg_type, payload, orchestrator, manifest, session_id, websocket
                )
            except Exception as exc:
                logger.exception(f"WS handler error on {msg_type}: {exc}")
                await websocket.send_json(serialize_event(ErrorEvent(
                    code="ws_handler_error",
                    message=str(exc),
                    fatal=False,
                )))

    except WebSocketDisconnect:
        logger.info(f"Session {session_id} disconnected.")


async def _handle_ws_message(
    msg_type: str,
    payload: Dict[str, Any],
    orchestrator: OrchestratorAgent,
    manifest: SessionManifest,
    session_id: str,
    websocket: WebSocket,
) -> None:
    if msg_type in ("answer", "draft_plan"):
        text = payload.get("text", "")
        rigor = RigorProfile(payload.get("rigor", RigorProfile.MAKER.value))
        mode = EntryMode(payload.get("mode", EntryMode.DESIGN.value))
        plan = await orchestrator.draft_plan_for_user(
            manifest, text, rigor=rigor, entry_mode=mode,
        )
        plans[session_id] = plan
        manifest.design_brief = plan.summary()
        return

    if msg_type == "patch_plan":
        plan_id = payload.get("plan_id")
        plan = plans.get(session_id)
        if plan is None or plan.plan_id != plan_id:
            await websocket.send_json(serialize_event(ErrorEvent(
                code="plan_not_found",
                message=f"No plan {plan_id} for this session",
            )))
            return
        batch = PlanPatchBatch(
            plan_id=plan_id,
            patches=[PlanPatch(**p) for p in payload.get("patches", [])],
        )
        plan = await orchestrator.apply_plan_patches(plan, batch)
        plans[session_id] = plan
        return

    if msg_type == "lock_plan":
        plan = plans.get(session_id)
        if plan is None:
            await websocket.send_json(serialize_event(ErrorEvent(
                code="plan_not_found", message="No plan in session",
            )))
            return
        plan = await orchestrator.lock_plan(plan)
        plans[session_id] = plan
        return

    if msg_type == "run_build":
        plan = plans.get(session_id)
        if plan is None:
            await websocket.send_json(serialize_event(ErrorEvent(
                code="plan_not_found", message="No plan in session",
            )))
            return
        if not plan.is_locked:
            plan = await orchestrator.lock_plan(plan)
            plans[session_id] = plan
        candidate_count = int(payload.get("candidate_count", 1))
        await orchestrator.run_build(plan, candidate_count=candidate_count)
        return

    text = payload.get("text", "")
    response = await orchestrator.plan_and_route(manifest, text)
    await websocket.send_json({
        "event_type": "question",
        "payload": {
            "question_text": response.get("question"),
            "suggestions": response.get("suggestions"),
            "is_complete": not response.get("needs_clarification", True),
        },
    })


@app.post("/api/generate")
async def trigger_forge(payload: Dict[str, Any]) -> Dict[str, Any]:
    session_id = payload.get("session_id")
    manifest = manifests.get(session_id)
    if not manifest or not manifest.design_brief:
        raise HTTPException(status_code=400, detail="Invalid session state")

    architect = ArchitectAgent()
    _ = ManufacturingAgent()
    _ = QualityAgent()

    cad_result = await architect.generate_cad_code(manifest.design_brief)
    return {"status": "processing", "cad_format": cad_result.get("format")}


@app.get("/api/plan/{session_id}")
async def get_plan(session_id: str) -> Dict[str, Any]:
    plan = plans.get(session_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="No plan in session")
    return plan.model_dump(mode="json")


# Static assets (frontend bundle)
app.mount("/static", StaticFiles(directory="web"), name="static")

# Per-run artifact mount — incremental GLBs, STEP/STL exports, toolpath previews.
# Created lazily by CADBuilder; we ensure the directory exists on boot so the
# StaticFiles mount has a target.
_RUNS_DIR = Path("output")
_RUNS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/runs", StaticFiles(directory=str(_RUNS_DIR)), name="runs")


@app.get("/")
async def root() -> HTMLResponse:
    with open("web/index.html") as f:
        return HTMLResponse(content=f.read())


@app.get("/tests/accuracy")
async def accuracy_dashboard() -> HTMLResponse:
    """Serve the accuracy harness dashboard."""
    with open("web/accuracy.html") as f:
        return HTMLResponse(content=f.read())


# Serve the small set of root-level frontend assets that index.html and
# accuracy.html load with relative paths (./styles.css, ./app.js, ./config.js).
# This keeps the same `web/` directory deployable as-is to GitHub Pages or HF
# Spaces while remaining served by FastAPI in local dev / Cloud Run.
_WEB_ROOT = Path("web")
for _asset in ("styles.css", "app.js", "config.js"):
    _path = _WEB_ROOT / _asset

    def _make_handler(p: Path):  # noqa: D401 — closure over file path
        async def _serve() -> FileResponse:
            return FileResponse(p)

        return _serve

    app.add_api_route(f"/{_asset}", _make_handler(_path), methods=["GET"])
