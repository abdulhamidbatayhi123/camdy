"""API-level tests for cam_strategy_only stage and strategy payload surfacing."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import src.server as server_module


class _ImmediateThread:
    """Thread shim that executes synchronously for deterministic tests."""

    def __init__(self, target, args=(), kwargs=None, daemon=None):
        self._target = target
        self._args = args
        self._kwargs = kwargs or {}

    def start(self):
        self._target(*self._args, **self._kwargs)


@pytest.mark.asyncio
async def test_api_generate_cam_strategy_only_passes_machine_constraints(monkeypatch):
    seen: dict = {}

    class _OrchestratorStub:
        def __init__(self, event_callback=None, runtime_overrides=None):
            pass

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
            seen["pipeline_stage"] = pipeline_stage
            seen["machine_constraints"] = machine_constraints
            seen["enable_flow_cam_planning"] = enable_flow_cam_planning
            return SimpleNamespace(
                success=True,
                error=None,
                design_brief=None,
                evaluation_report=None,
                output_files={"toolpath_strategy": "output/run_x/cam_toolpath_strategy.json"},
                total_cad_iterations=1,
                total_cam_iterations=0,
                total_time_seconds=1.0,
                toolpath_strategy={
                    "operations": [],
                    "estimated_machining_time_min": 1.2,
                    "safety_check_passed": True,
                },
                toolpath_strategy_file="output/run_x/cam_toolpath_strategy.json",
            )

    monkeypatch.setattr(server_module, "Orchestrator", _OrchestratorStub)
    monkeypatch.setattr(server_module.threading, "Thread", _ImmediateThread)

    request = server_module.GenerateRequest(
        prompt="Generate CAM strategy",
        stage="cam_strategy_only",
        machine_constraints={
            "max_rpm": 12000,
            "table_x_mm": 300.0,
            "table_y_mm": 200.0,
            "z_clearance_mm": 120.0,
            "tool_library": ["T1", "T2"],
        },
        enable_flow_cam_planning=True,
    )

    response = await server_module.start_generation(request)
    run_id = response["run_id"]

    assert seen["pipeline_stage"] == "cam_strategy_only"
    assert seen["enable_flow_cam_planning"] is True
    assert seen["machine_constraints"]["tool_library"] == ["T1", "T2"]
    assert server_module.active_runs[run_id]["status"] == "completed"


@pytest.mark.asyncio
async def test_api_run_status_surfaces_toolpath_strategy_payload(monkeypatch):
    class _OrchestratorStub:
        def __init__(self, event_callback=None, runtime_overrides=None):
            pass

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
                output_files={"toolpath_strategy": "output/run_payload/cam_toolpath_strategy.json"},
                total_cad_iterations=1,
                total_cam_iterations=0,
                total_time_seconds=1.0,
                toolpath_strategy={
                    "operations": [
                        {
                            "operation_type": "facing",
                            "tool_id": "T1",
                            "target_depth_mm": -0.5,
                            "feed_rate_mm_min": 300.0,
                            "spindle_rpm": 3000,
                        }
                    ],
                    "estimated_machining_time_min": 2.5,
                    "safety_check_passed": True,
                },
                toolpath_strategy_file="output/run_payload/cam_toolpath_strategy.json",
            )

    run_id = "run_payload"
    monkeypatch.setattr(server_module, "Orchestrator", _OrchestratorStub)

    server_module.active_runs[run_id] = {
        "status": "running",
        "stage": "initializing",
        "message": "Starting pipeline...",
        "result": None,
    }
    server_module.event_queues[run_id] = []

    server_module._run_pipeline_sync(
        run_id=run_id,
        prompt="CAM",
        design_brief_dict=None,
        stage="cam_strategy_only",
        runtime_overrides={},
        machine_constraints={
            "max_rpm": 10000,
            "table_x_mm": 250.0,
            "table_y_mm": 150.0,
            "z_clearance_mm": 100.0,
            "tool_library": ["T1"],
        },
        enable_flow_cam_planning=True,
    )

    response = await server_module.get_run_status(run_id)

    assert response["status"] == "completed"
    assert response["toolpath_strategy"]["safety_check_passed"] is True
    assert response["toolpath_strategy_file"].endswith("cam_toolpath_strategy.json")
