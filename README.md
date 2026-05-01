<div align="center">

# Camdy

**Prompt → editable plan → CAD → CAM, in one conversation.**

A multi-agent pipeline that turns a natural-language brief into a manufacturable
mechanical part, with a measurable accuracy benchmark to back the claim.

[![accuracy](https://img.shields.io/badge/benchmark-100%25%20pass%20%C2%B7%20mean%200.94-2ea043)](output/accuracy_report.json)
[![tests](https://img.shields.io/badge/tests-47%2F47%20passing-2ea043)](#testing)
[![python](https://img.shields.io/badge/python-3.10%2B-3776ab)](pyproject.toml)
[![license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[Live demo](#live-demo) · [Architecture](#architecture) · [Accuracy benchmark](#accuracy-benchmark) · [Quick start](#quick-start)

</div>

---

## What this is

Camdy is the first integrated multi-agent CAD/CAM system I'm aware of that ships
with a **measurable geometric-accuracy benchmark**. You type what you want; the
system drafts an editable engineering plan; you accept or tweak it; a sequence
of deterministic skills builds the part, voxel-by-voxel, in a hologram viewport;
the same skills emit collision-checked G-code on the way out.

Most "AI CAD" demos stop at "look, it generated a STEP file." Camdy commits to
a number: against nine hand-authored reference parts, the pipeline currently
hits **100 % pass rate, mean composite score 0.94, median 1.00.** The benchmark
runs offline on every PR.

## Live demo

> Coming with the v1 deploy — see [DEPLOY.md](DEPLOY.md). The Hugging Face Space
> is the single-URL portfolio link; Cloud Run hosts the backend; GitHub Pages
> serves the static frontend.

| Surface | Link |
|---|---|
| Hugging Face Space (single URL, end-to-end) | _pending deploy_ |
| Frontend (GitHub Pages) | _pending deploy_ |
| Backend (Cloud Run) | _pending deploy_ |
| 60-second screen recording | [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) |

## Screenshots

> Drop your captures into `docs/screenshots/` and the README will render them.

| | |
|---|---|
| ![Hologram viewport](docs/screenshots/hologram.png) | ![Plan card](docs/screenshots/plan.png) |
| The hologram viewport — incremental GLB build with a per-feature dissolve shader. | The editable plan card — the "design contract" between the user and the agents. |
| ![Accuracy dashboard](docs/screenshots/accuracy.png) | ![End-to-end run](docs/screenshots/run.png) |
| `/tests/accuracy` — the harness output, rendered. 27/27 runs pass. | A full conversation: prompt → plan → build → CAM. |

## Architecture

Three acts in the UI, four agents on the backend, ten deterministic skills
underneath.

```
┌──────────────────────────────────────────────────────────────────────┐
│  UI    Intent  ─►  Plan  ─►  Build (hologram)                        │
└────────┬─────────────┬────────────┬──────────────────────────────────┘
         │             │            │
         ▼             ▼            ▼
   ┌────────────┐  ┌────────┐  ┌──────────────────┐
   │ Architect  │  │ Quality│  │ Manufacturing    │
   │ (CAD plan) │  │ (gates)│  │ (CAM strategy)   │
   └─────┬──────┘  └────┬───┘  └─────────┬────────┘
         │              │                │
         └──────►  Orchestrator  ◄───────┘
                       │
                       ▼
   ┌──────────────────────────────────────────────────────────┐
   │  Skills (deterministic, parametric)                      │
   │  9 CAD skills · 1 CAM skill · CSG via manifold3d         │
   │  → incremental GLB · → G-code · → STEP/STL               │
   └──────────────────────────────────────────────────────────┘
                       │
                       ▼
   ┌──────────────────────────────────────────────────────────┐
   │  Accuracy harness                                        │
   │  9 reference parts × 3 prompts each = 27 runs            │
   │  bbox · volume · Hausdorff · voxel-IoU · composite score │
   └──────────────────────────────────────────────────────────┘
```

Three architectural decisions worth flagging:

1. **The plan is the contract.** Agents don't free-write CadQuery scripts. They
   emit a structured `DesignPlan` of typed `FeatureOp`s — `extrude`,
   `bool_subtract`, `pattern_circular`, with explicit `subtract_kind` for
   cutter geometry. The UI renders the plan as cards the user can edit before
   any geometry is built. Drift from "agent wrote weird code" is impossible.

2. **CSG is real, not concatenation.** Boolean ops go through `manifold3d`, not
   mesh concatenation. This is what made the accuracy benchmark stop lying:
   ground-truth meshes built from `union`/`difference` actually align with what
   the skills produce.

3. **The harness is offline by default.** A 27-run accuracy sweep on every PR
   would burn LLM quota fast. The deterministic
   `IntentAgent.synthetic_brief_from_text` + `draft_plan_heuristic()` pair lets
   the harness run with no network, no API keys, and reproducible numbers.
   `--llm` enables the real Gemini path when you want it.

## Accuracy benchmark

Nine hand-authored reference parts, three prompts each, scored on a composite
of bbox error, volume error, Hausdorff distance, and voxel IoU.

| Part | Composite score | Status |
|---|---:|---|
| `enc.electronics_box_60x40` | **1.00** | pass × 3 |
| `mech.flange_4bolt_d80` | **1.00** | pass × 3 |
| `mech.hex_bolt_m8x30` | **1.00** | pass × 3 |
| `print.knob_knurled_d30` | **1.00** | pass × 3 |
| `struct.bracket_l_60x80` | **1.00** | pass × 3 |
| `print.calibration_cube_20` | **0.99** | pass × 3 |
| `mech.shaft_keyed_d20` | **0.92** | pass × 3 |
| `mech.spur_gear_20t_m2` | **0.92** | pass × 3 |
| `enc.heatsink_finned_40x40` | **0.62** | pass × 3 |

**27 / 27 runs pass · mean 0.94 · median 1.00.**

Reproduce locally:

```bash
python -m src.eval.accuracy_harness
# → 27/27 passed (100.0%)
# → output/accuracy_report.json
```

The dashboard at `http://localhost:8000/tests/accuracy` renders the JSON.

## Quick start

```bash
# 1. Install
pip install -e ".[dev]"
cp .env.example .env

# 2. Auth (Vertex AI Application Default Credentials)
gcloud auth application-default login
# or, if you don't have gcloud:
python setup_adc.py

# 3. Configure .env — set GOOGLE_CLOUD_PROJECT

# 4. Run
python -m src.server
# → http://localhost:8000
```

The frontend has a `?mock=1` mode that runs the whole UI flow without the
backend, useful for screenshotting.

## Testing

```bash
python -m pytest -v              # 47/47
python -m src.eval.accuracy_harness   # 27/27, ~30s
```

| Suite | Status |
|---|---|
| `test_v2_phase1.py` | 18 / 18 |
| `test_v2_phase3.py` | 6 / 6 |
| `test_v2_phase4.py` | 10 / 10 |
| `test_models.py` | 13 / 13 |
| Accuracy harness | **27 / 27** |

## Repo layout

```
src/
  agents/         Orchestrator, Architect, Quality, Manufacturing
  skills/         9 CAD skills + 1 CAM skill (deterministic, parametric)
  cad/            Incremental GLB synth, manifold3d-backed CSG accumulator
  cam/            G-code emitter, machine-constraint gates
  eval/           Geometric diff metrics + harness runner
  server.py       FastAPI + WebSocket protocol (/api, /ws)
web/              Frontend (vanilla JS, three.js, dark + light)
tests/
  reference_parts/  9 hand-authored ground-truth specs
  test_v2_*.py      Unit tests
output/           Per-run artifacts + accuracy_report.json
docs/             Write-up, demo script, CV blurb, screenshots
```

## Status & roadmap

- **v1 (this repo):** 9 reference parts, 100 % pass, single-user, web UI,
  3-axis CAM. **Shipped.**
- **v1.1:** add 21 more reference parts toward a 30-part library; real
  CadQuery/OCCT STEP export in the build pipeline; DFM scorer (min wall, draft,
  undercut).
- **v2:** 5-axis CAM (schemas already accept it), GD&T tolerancing, assembly
  support, true multimodal vision (image + video) end-to-end.

See [STATE.md](STATE.md) for the running phase board and [BUILD_LOG.md](BUILD_LOG.md)
for session-by-session diary entries.

## Background docs

- [`CAMDY_V2_BLUEPRINT.md`](CAMDY_V2_BLUEPRINT.md) — the architecture proposal.
- [`FLOW_ENGINEERING_PATTERNS.md`](FLOW_ENGINEERING_PATTERNS.md),
  [`FLOW_ENGINEERING_IMPLEMENTATION.md`](FLOW_ENGINEERING_IMPLEMENTATION.md) —
  the deterministic-by-default architecture.
- [`docs/WRITEUP.md`](docs/WRITEUP.md) — the LinkedIn / Medium write-up.
- [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md) — 60-second demo shot list.
- [`DEPLOY.md`](DEPLOY.md) — Cloud Run, GitHub Pages, Hugging Face Space steps.

## License

MIT — see [LICENSE](LICENSE).

Built by **Abdulhamid Batayhi** ([@abdulhamidbataihi](mailto:abdulhamidbataihi@gmail.com)).
