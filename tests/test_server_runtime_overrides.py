"""Tests for runtime override propagation in server pipeline runner."""

from __future__ import annotations

from types import SimpleNamespace

import src.server as server_module


def test_run_pipeline_sync_passes_runtime_overrides(monkeypatch):
    seen: dict = {}

    class _OrchestratorStub:
        def __init__(self, event_callback=None, runtime_overrides=None):
            seen["runtime_overrides"] = runtime_overrides

        def run(
            self,
            user_prompt,
            run_id,
            design_brief=None,
            pipeline_stage="cad_only",
            resume_state=None,
            machine_constraints=None,
            enable_flow_cam_planning=False,
        ):
            return SimpleNamespace(
                success=True,
                error=None,
                design_brief=None,
                evaluation_report=None,
                output_files={},
                total_cad_iterations=1,
                total_cam_iterations=0,
                total_time_seconds=1.0,
            )

    monkeypatch.setattr(server_module, "Orchestrator", _OrchestratorStub)

    run_id = "run_override_test"
    server_module.active_runs[run_id] = {
        "status": "running",
        "stage": "initializing",
        "message": "starting",
        "result": None,
    }
    server_module.event_queues[run_id] = []

    overrides = {
        "enable_skill_router": True,
        "skill_router_policy_mode": "policy_only",
        "total_run_time_budget_seconds": 120,
    }

    server_module._run_pipeline_sync(
        run_id=run_id,
        prompt="test",
        design_brief_dict=None,
        stage="cad_only",
        resume_state=None,
        runtime_overrides=overrides,
    )

    assert seen["runtime_overrides"] == overrides
    assert server_module.active_runs[run_id]["status"] == "completed"
