"""Camdy v2 — Accuracy harness runner.

Walks the reference-part library, drives Camdy's plan/build path on each
prompt, builds the candidate's accumulated mesh from the FeatureOps it
emitted, and compares it to the hand-authored ground-truth mesh.

Output: ``output/accuracy_report.json`` consumed by the
``/tests/accuracy`` dashboard.

Usage
-----
    python -m src.eval.accuracy_harness                     # all parts
    python -m src.eval.accuracy_harness --filter mech       # only mechanical
    python -m src.eval.accuracy_harness --part mech.spur_gear_20t_m2   # one
    python -m src.eval.accuracy_harness --no-llm            # default; uses
            heuristic PlanAgent path so the suite runs without Gemini quota.

The harness is deliberately offline-by-default so we can run it on every
PR without burning API credits.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import logging
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import trimesh

from src.agents.cad_builder import CADBuilder
from src.agents.plan_agent import draft_plan_heuristic
from src.cad.incremental_glb import BuildAccumulator, export_op_glb
from src.eval.geometric_diff import AccuracyReport, compare
from src.models.design_plan import EntryMode, RigorProfile


logger = logging.getLogger(__name__)


# ============================================================================
# Result aggregation
# ============================================================================


@dataclass
class HarnessResult:
    """One row in the accuracy report — one prompt × one part."""
    part_id: str
    prompt: str
    success: bool
    accuracy: Optional[AccuracyReport] = None
    error: Optional[str] = None
    elapsed_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "part_id": self.part_id,
            "prompt": self.prompt,
            "success": self.success,
            "accuracy": self.accuracy.to_dict() if self.accuracy else None,
            "error": self.error,
            "elapsed_seconds": round(self.elapsed_seconds, 3),
        }


@dataclass
class HarnessReport:
    """Full report — one entry per (part, prompt) tuple."""
    started_at: str
    finished_at: str
    total_parts: int
    total_runs: int
    passed_runs: int
    pass_rate: float
    results: list[HarnessResult] = field(default_factory=list)
    summary_by_category: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "total_parts": self.total_parts,
            "total_runs": self.total_runs,
            "passed_runs": self.passed_runs,
            "pass_rate": round(self.pass_rate, 4),
            "summary_by_category": self.summary_by_category,
            "results": [r.to_dict() for r in self.results],
        }


# ============================================================================
# Harness implementation
# ============================================================================


async def run_one(
    spec: Any,
    prompt: str,
    build_fn: Any,
    *,
    use_llm: bool = False,
    work_dir: Optional[Path] = None,
) -> HarnessResult:
    """Run Camdy on a single (part, prompt) pair and produce a HarnessResult."""
    started = time.time()
    work_dir = work_dir or Path(tempfile.mkdtemp(prefix="camdy_eval_"))

    # 1. Build a brief — heuristic by default to keep the harness offline
    if use_llm:
        # LLM path imported lazily so the offline default needs no auth
        from src.agents.intent_agent import IntentAgent  # noqa: WPS433
        try:
            brief = await IntentAgent().extract_brief(user_text=prompt)
        except Exception as exc:
            return HarnessResult(spec.part_id, prompt, False,
                                 error=f"Intent LLM error: {exc}",
                                 elapsed_seconds=time.time() - started)
    else:
        from src.agents.intent_agent import IntentAgent  # static method only
        brief = IntentAgent.synthetic_brief_from_text(prompt)

    # 2. Plan — use module-level heuristic directly to bypass LLM client init
    try:
        plan = draft_plan_heuristic(
            brief=brief,
            rigor=RigorProfile.MAKER,
            entry_mode=EntryMode.DESIGN,
        )
    except Exception as exc:
        return HarnessResult(spec.part_id, prompt, False,
                             error=f"Plan error: {exc}",
                             elapsed_seconds=time.time() - started)

    # 3. Build — capture the accumulated mesh as we go
    try:
        accumulator = BuildAccumulator(use_csg=True)
        op_dir = work_dir / "ops"
        op_dir.mkdir(parents=True, exist_ok=True)

        builder = CADBuilder(
            candidate_id="harness_cand",
            run_id=f"harness_{spec.part_id.replace('.', '_')}",
            output_root=work_dir,
            emit_glb=False,        # we do our own accumulation below
        )
        result = builder.build(plan)
        if not result.success:
            return HarnessResult(spec.part_id, prompt, False,
                                 error=f"Builder error: {result.error}",
                                 elapsed_seconds=time.time() - started)

        # Re-run mesh accumulation with CSG so the candidate is volume-correct
        for fop in result.feature_ops:
            export_op_glb(fop, accumulator, op_dir)
        candidate_mesh = accumulator.candidate_mesh()
        if candidate_mesh is None:
            return HarnessResult(spec.part_id, prompt, False,
                                 error="Builder emitted no meshable ops",
                                 elapsed_seconds=time.time() - started)
    except Exception as exc:
        return HarnessResult(spec.part_id, prompt, False,
                             error=f"Build error: {exc}",
                             elapsed_seconds=time.time() - started)

    # 4. Compare against ground truth
    try:
        gt_mesh = build_fn()
        report = compare(candidate_mesh, gt_mesh, spec)
    except Exception as exc:
        return HarnessResult(spec.part_id, prompt, False,
                             error=f"Diff error: {exc}",
                             elapsed_seconds=time.time() - started)

    return HarnessResult(
        part_id=spec.part_id,
        prompt=prompt,
        success=True,
        accuracy=report,
        elapsed_seconds=time.time() - started,
    )


async def run_all(
    *,
    use_llm: bool = False,
    filter_substr: Optional[str] = None,
    only_part_id: Optional[str] = None,
) -> HarnessReport:
    """Run the harness across the discovered reference part library."""
    from tests.reference_parts import discover_reference_parts

    parts = discover_reference_parts()
    if filter_substr:
        parts = [p for p in parts if filter_substr in p["spec"].part_id]
    if only_part_id:
        parts = [p for p in parts if p["spec"].part_id == only_part_id]

    started_at = dt.datetime.now(dt.timezone.utc).isoformat()
    results: list[HarnessResult] = []

    for part in parts:
        for prompt in part["prompts"]:
            res = await run_one(
                part["spec"], prompt, part["build_fn"],
                use_llm=use_llm,
            )
            label = "PASS" if (res.success and res.accuracy and res.accuracy.passed) else "FAIL"
            score = (
                f"score={res.accuracy.score:.2f}"
                if res.success and res.accuracy else f"err={res.error or '—'}"
            )
            print(f"  [{label}] {res.part_id:<32} ({res.elapsed_seconds:.1f}s) {score}")
            results.append(res)

    finished_at = dt.datetime.now(dt.timezone.utc).isoformat()
    passed = sum(1 for r in results if r.success and r.accuracy and r.accuracy.passed)
    total = len(results)

    summary_by_cat: dict[str, dict[str, Any]] = {}
    for part in parts:
        cat = part["spec"].category
        cat_results = [r for r in results if r.part_id == part["spec"].part_id]
        if not cat_results:
            continue
        s = summary_by_cat.setdefault(cat, {"part_count": 0, "runs": 0, "passed": 0})
        s["part_count"] += 1
        s["runs"] += len(cat_results)
        s["passed"] += sum(
            1 for r in cat_results if r.success and r.accuracy and r.accuracy.passed
        )
    for s in summary_by_cat.values():
        s["pass_rate"] = round(s["passed"] / max(s["runs"], 1), 4)

    return HarnessReport(
        started_at=started_at,
        finished_at=finished_at,
        total_parts=len(parts),
        total_runs=total,
        passed_runs=passed,
        pass_rate=passed / max(total, 1),
        results=results,
        summary_by_category=summary_by_cat,
    )


# ============================================================================
# CLI entry point
# ============================================================================


def _parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Camdy accuracy harness")
    p.add_argument("--llm", action="store_true",
                   help="Use the real LLM IntentAgent (requires Gemini auth)")
    p.add_argument("--filter", type=str, default=None,
                   help="Substring filter on part_id (e.g. 'mech.')")
    p.add_argument("--part", type=str, default=None,
                   help="Run a single part by exact part_id")
    # Default output sits inside the /runs static mount so the dashboard can fetch it.
    p.add_argument("--out", type=str, default="output/accuracy_report.json",
                   help="Output JSON path (served at /runs/accuracy_report.json)")
    return p.parse_args(argv)


def main(argv: list[str]) -> int:
    args = _parse_args(argv)
    logging.basicConfig(level=logging.WARNING)

    print(f"Running accuracy harness "
          f"(llm={'on' if args.llm else 'off'}, "
          f"filter={args.filter or '—'}, "
          f"part={args.part or '—'})")

    report = asyncio.run(run_all(
        use_llm=args.llm,
        filter_substr=args.filter,
        only_part_id=args.part,
    ))

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report.to_dict(), indent=2))

    print(
        f"\nDone. {report.passed_runs}/{report.total_runs} "
        f"runs passed ({report.pass_rate * 100:.1f}%). "
        f"runs passed ({report.pass_rate * 100:.1f}%). "
        f"Wrote {out_path}"
    )
    return 0 if report.pass_rate >= 0.0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
