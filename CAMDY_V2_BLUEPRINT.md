# Camdy v2 — Architecture & Experience Blueprint

**Author:** Camdy Co-architect (AI)
**Date:** April 29, 2026
**Status:** Proposal — pending user approval before any code changes
**Reads alongside:** `FLOW_ENGINEERING_PATTERNS.md`, `FLOW_ENGINEERING_IMPLEMENTATION.md`, `WAVE_3_DELIVERY_SUMMARY.md`

---

## 0. TL;DR

Camdy already has the strongest foundation in the open generative-CAD/CAM space: strict Pydantic contracts, circuit breakers, constrained Gemini decoding, parallel candidates, an evaluator-synthesizer loop, an Expert Council, and a CAM stage. What it does not yet have is the **experience** that makes a non-engineer feel they are sitting next to an expert: an editable plan you negotiate before any work starts, a build that materializes like a hologram instead of popping in as a finished STL, a CAM-only entrance for users who already have geometry, light + dark themes, and an agent map that is small enough to stay fast and cheap on Gemini.

This blueprint proposes a **consolidation, not a rewrite**: collapse 17 agent files into 7, introduce a single editable `DesignPlan` artifact that is the user's contract with the system, stream `FeatureOp` events that drive a progressive Three.js build, and ship a three-act UI (Intent → Plan → Build) in both light and dark with the design language we admire from Apple, Linear, Vercel v0, and Claude. The first deliverable behind this proposal is a 30-part accuracy harness so the prototype is provable, not just pretty.

---

## 1. What Camdy Becomes

### 1.1 Positioning

The 2026 generative-CAD landscape is split:

- **Zoo / Zookeeper** ships conversational text-to-CAD that produces editable B-rep models, but stops at geometry and explicitly lacks manufacturing constraints, tolerances, and assembly logic.
- **CloudNC CAM Assist, Toolpath, Mastercam Aire, LimitlessCNC** generate up to 80% of toolpaths inside Fusion / Mastercam, but they assume you already have the CAD and a host application.
- **Onshape, nTopology, Autodesk Fusion AI** add generative features inside an existing CAD product, not as the product itself.

There is no agent today that sits at the seam — that takes a prompt, an image, or a video, decides whether the user wants CAD, CAM, or both, asks the right questions like a human expert, and produces a manufacturable outcome with a single coherent UI. That is Camdy's slot.

### 1.2 Three Entry Modes

The same orchestrator handles all three; what differs is which stages run.

| Mode | Trigger | Stages Run |
|---|---|---|
| **Design Mode** | "Design me a…" / image of a finished part / video | Intent → Plan → CAD Build → (optional) CAM |
| **Manufacture Mode** | User uploads STEP/STL/IGES + machine info | Intent → Plan → CAM Build only |
| **Tutor Mode** | "Help me with my homework" / explicit student toggle | Intent → Plan with explanations → CAD Build, no aggressive CAM |

The user picks a mode chip in the Intent act, or the orchestrator infers it from inputs and confirms with one chip-row.

### 1.3 Persona-Aware Rigor

The same agents run for every persona; what changes is a `RigorProfile` dial in the manifest.

```
RigorProfile = {
  "tutor":      { tolerances: relaxed,  cam: off,    explanations: on,  questions: scaffold },
  "maker":      { tolerances: ±0.2mm,   cam: fdm,    explanations: light, questions: 3-5 },
  "engineer":   { tolerances: ±0.05mm,  cam: cnc,    explanations: off, questions: as-needed },
  "cam-only":   { tolerances: from-step, cam: full, explanations: off, questions: machine-only }
}
```

This is one knob, not four code paths. Less surface, fewer bugs, easier to A/B.

---

## 2. Agent Architecture (Consolidated)

### 2.1 What's Wrong With the Current Map

The repo currently has 17 files under `src/agents/`. Two of them are skill routers (`skill_router.py` and `skill_router_flow_engineering.py`). Several are thin wrappers that exist for historical reasons. Anthropic's published guidance is unambiguous: decompose by **context** (what data the unit needs) not by **type of work** (planning vs. generation vs. evaluation), because work-type decomposition forces constant coordination overhead. Multi-agent systems already use ~15× the tokens of a single chat — every redundant agent is a tax we pay every run.

### 2.2 The Proposed Topology

```
                           ┌──────────────────┐
                           │   Orchestrator   │  Gemini 2.5 Pro
                           │  (conversation,  │  one context, owns SessionManifest
                           │   plan, routing) │  single-question rule + plan artifact
                           └────────┬─────────┘
                                    │
                   ┌────────────────┼────────────────┐
                   ▼                ▼                ▼
          ┌────────────────┐ ┌──────────────┐ ┌────────────────┐
          │  Intent Agent  │ │ Plan Agent   │ │ Verifier Agent │   stage agents
          │  (multimodal:  │ │ (DesignPlan  │ │ (geometry +    │   sequential
          │  parse prompt, │ │  drafting,   │ │  manufacturing │   Pro for plan,
          │  images,video) │ │  skill pick) │ │  safety check) │   Flash for I&V
          └────────────────┘ └──────┬───────┘ └────────────────┘
                                    │
                    spawned in parallel, isolated context
                    ┌───────────────┼───────────────┐
                    ▼               ▼               ▼
            ┌──────────────┐ ┌──────────────┐ ┌──────────────┐
            │ CAD Builder  │ │ CAD Builder  │ │ CAM Builder  │   build subagents
            │  candidate 1 │ │  candidate 2 │ │  candidate 1 │   N parallel each
            │   Flash      │ │    Flash     │ │     Flash    │   condense → typed
            └──────┬───────┘ └──────┬───────┘ └──────┬───────┘   payload only
                   │                │                │
                   └────────────────┴────────────────┘
                                    │
                    ┌───────────────▼───────────────┐
                    │  Skills (no LLM, just code)   │   stateless functions
                    │  gear.spur, bracket.lightweight│  Pydantic + CadQuery
                    │  cam.adaptive_clear, etc.     │   pure, testable
                    └───────────────────────────────┘
```

Four layers, four roles, well-bounded contexts.

### 2.3 Layer 1 — Orchestrator (1 agent, full context)

Owns the websocket, the `SessionManifest`, and the conversation transcript. Already exists; keep it. Adds two responsibilities:

1. **Plan artifact authorship.** When `IntentAgent` returns enough information, the orchestrator authors the first `DesignPlan` and emits a `plan_proposed` event. The user can edit it; every edit comes back as a structured patch.
2. **Mode routing.** Reads the `RigorProfile` and decides whether to run CAD, CAM, or both, and how many candidates to spawn.

### 2.4 Layer 2 — Stage Agents (3 agents, sequential, well-bounded)

| Agent | Model | Input | Output | Replaces |
|---|---|---|---|---|
| **IntentAgent** | Gemini 2.5 Pro Vision | prompt + images + video frames | `DesignBriefStrict` | `orchestrator.parse_video_context`, `planner.py` |
| **PlanAgent** | Gemini 2.5 Pro | `DesignBriefStrict` + skill catalog | `DesignPlan` (CAD ops + CAM strategy + tool/process) | `architect.py`, both skill routers, `synthesizer.py` |
| **VerifierAgent** | Gemini 2.5 Flash | candidate geometry + STEP + G-code | `VerificationReport` | `evaluator.py`, `cam_evaluator.py`, `inspector.py` |

PlanAgent is where the "engineer-like thinking" happens — it picks the right skills, recommends the manufacturing process (3-axis vs. 5-axis vs. FDM vs. SLA based on geometry, volume, material, tolerances), and proposes a tool list. The user sees this output as the editable plan card.

### 2.5 Layer 3 — Build Subagents (parallel, context-isolated)

CADBuilder and CAMBuilder run on Gemini 2.5 Flash. They consume only the plan section relevant to their candidate (one section, not the whole manifest), call deterministic skills to produce code, execute it, and return a typed payload (BRep summary + STEP path + render path). They do **not** see each other's output during a round; the orchestrator runs them in parallel and the VerifierAgent ranks the results.

This is the canonical orchestrator-worker pattern: parallel context windows, condensed payloads, no cross-talk.

### 2.6 Layer 4 — Skills (no LLM, pure code)

Skills are the smallest unit of capability. They are Python modules with strict Pydantic input/output schemas and no LLM call. Examples:

```
src/skills/cad/
  gear_spur.py          # input: module, teeth, face_width → output: CadQuery code + STEP
  gear_helical.py
  bracket_lightweight.py
  enclosure_electronics.py
  housing_bearing.py
  threaded_rod.py
  flange.py
  shaft_keyed.py

src/skills/cam/
  facing.py             # input: stock, tool, depth → output: toolpath JSON
  adaptive_clearing.py
  contour_2d.py
  drill_pattern.py
  pocket_3d.py
  finishing_parallel.py

src/skills/inspection/
  geometric_diff.py     # compare two STEP files
  manufacturability.py  # min wall, draft, undercut checks
  collision_check.py    # CAM toolpath vs. fixture
```

A skill is a deterministic engineering routine. The PlanAgent picks which to use; the BuilderAgent calls them. **This is the right level of decomposition** — by data (what does this routine need?), not by phase (am I planning or building?).

### 2.7 Council Becomes Optional, Not Default

The current Expert Council (`council.py`) is excellent for high-stakes engineering review but adds tokens and time on every run. Move it from "optional flag" to "auto-triggered when the manifest contains safety-critical signals" (load-bearing parts, high pressure, food-contact, safety factor < 2.0). Otherwise `VerifierAgent` is sufficient. This is the safety/cost balance Anthropic recommends: spawn more agents only when value clearly exceeds the cost.

### 2.8 File-by-file Consolidation Plan

| Today | Tomorrow | Action |
|---|---|---|
| `orchestrator.py` | `orchestrator.py` | Keep; add `DesignPlan` authoring + patch handling |
| `planner.py`, `architect.py` | `intent_agent.py`, `plan_agent.py` | Split by responsibility |
| `skill_router.py`, `skill_router_flow_engineering.py` | folded into `plan_agent.py` | Delete; routing is now part of planning |
| `generator.py`, `cam_generator.py` | `cad_builder.py`, `cam_builder.py` | Rename + thin out (most logic moves to skills) |
| `evaluator.py`, `cam_evaluator.py`, `inspector.py` | `verifier.py` | Merge; one verification surface |
| `synthesizer.py` | `iterator.py` | Rename for clarity |
| `council.py` | `council.py` | Keep, but auto-gated |
| `specialist.py`, `flow_skills.py` | `src/skills/` package | Move; these are skills, not agents |
| `base.py` | `base.py` | Keep |

**Net: 17 agent files → 7 agent files + a clean `skills/` package.** Less surface, faster onboarding, fewer bugs.

---

## 3. Context & Cost Strategy

### 3.1 Model Cascade

| Role | Model | Why |
|---|---|---|
| Orchestrator (lead, user-facing) | Gemini 2.5 Pro | Best dialogue + reasoning, owns the conversation |
| IntentAgent (vision) | Gemini 2.5 Pro Vision | Multimodal grounding |
| PlanAgent (skill picking) | Gemini 2.5 Pro | High-stakes routing decision |
| VerifierAgent | Gemini 2.5 Flash | Structured I/O, rubric-style evaluation |
| CADBuilder × N | Gemini 2.5 Flash | Parallel candidates, cost-sensitive |
| CAMBuilder × N | Gemini 2.5 Flash | Same |
| Skills | none | Deterministic Python |

Empirically (Anthropic's published numbers), a Pro-lead + Flash-subagents cascade outperforms a single-Pro pipeline by ~90% on research evals while controlling cost. Camdy's load is similar in shape.

### 3.2 Manifest as Single Source of Truth

The `SessionManifest` already exists. Tighten it:

- Compact-by-default: every field has a "summary" form for inter-agent payloads.
- Patch-based updates: every agent emits `JSON Patch` operations against the manifest, not full replacements.
- Pinned vs. ephemeral: pinned slices (DesignBrief, DesignPlan, latest STEP) follow each subagent; ephemeral slices (transcript, tool logs) stay only with the orchestrator.

### 3.3 Token Budgets per Run

| Stage | Input | Output | Notes |
|---|---|---|---|
| Intent | 8K | 2K | One Pro call, vision when present |
| Plan | 12K | 4K | Skill catalog cached as prompt prefix |
| CAD candidates × 3 | 6K each | 3K each | Flash, parallel |
| Verify | 8K | 2K | Flash |
| CAM candidates × 2 | 5K each | 3K each | Flash, parallel, only if mode includes CAM |
| Iterate (if needed) | 4K | 2K | Synthesizer |
| **Total typical run** | ~60K input | ~25K output | Order of magnitude under context limits |

Prompt-prefix caching (system prompts, skill catalog, machine library) cuts input cost ~70% on repeat runs. Hard `total_run_time_budget_seconds` already exists; keep it.

### 3.4 Hallucination Containment

Three layers, in order of strength:

1. **Constrained decoding** (already done) — every LLM output is a Pydantic schema.
2. **Skill dispatch** — once the plan is locked, geometry is generated by deterministic Python, not by an LLM that "writes CadQuery code." The LLM picks parameters; the skill produces code.
3. **VerifierAgent + geometric diff** — every candidate is checked against the brief's hard constraints (bbox, mass, wall thickness, tolerance) using OpenCascade `ShapeAnalysis`, not an LLM.

This is how we get to a prototype that is **provably accurate**, which the user named as the prototype's core goal.

---

## 4. CAD/CAM Stack

### 4.1 CAD Kernel

Stay on **CadQuery** (OCCT-based) for v1. It is what the existing code is built on, the docs are good, and the OCCT primitives are compatible with `build123d` if we want to migrate later. Wrap it behind a `BRepEngine` interface so the engine is swappable:

```python
class BRepEngine(Protocol):
    def execute_ops(self, ops: list[FeatureOp]) -> BRepHandle: ...
    def export_step(self, handle: BRepHandle, path: Path) -> None: ...
    def export_stl(self, handle: BRepHandle, path: Path, deflection: float = 0.1) -> None: ...
    def export_glb(self, handle: BRepHandle, path: Path, draco: bool = True) -> None: ...
    def shape_analysis(self, handle: BRepHandle) -> ShapeAnalysisReport: ...
```

This is a one-day refactor that pays off forever.

### 4.2 Export Formats

| Format | Purpose |
|---|---|
| STEP (AP214) | Canonical CAD interchange, what engineers ship |
| STL | 3D printing |
| GLB + Draco | Viewport streaming, ~10× smaller than STL |
| SVG (top + iso views) | Plan card thumbnail and homework export |

The viewport renders GLB; downloads serve STEP/STL.

### 4.3 CAM Layer

Existing `cam/{toolpath,gcode,simulator,machine}.py` is solid. Add:

- **Machine library** at `src/cam/machines/` — JSON files for the most common 3-axis CNCs (Tormach, Haas Mini Mill, Bambu X1C for FDM, Bambu A1, Prusa MK4, Form 4 for SLA). Each defines work envelope, RPM range, tool changer, etc.
- **Tool library** at `src/cam/tools/` — JSON catalog of common end mills, drills, FDM nozzles. PlanAgent recommends from this library; CAMBuilder consumes.
- **G-code postprocessors** — separate Mach3, Grbl, Marlin, LinuxCNC, Bambu/PrusaSlicer flavor outputs.

5-axis CAM is **explicitly out of scope for v1** (open question for you below).

### 4.4 Simulation

Keep `simulator.py`. Add a server-side render of toolpath sweep against stock + fixture, output as a short MP4 the frontend can play in the verification phase. This is what convinces a CAM operator the toolpath is real.

---

## 5. The "Hologram" Build Visualization

This is the experience moment. Here is exactly how it works.

### 5.1 The Protocol — `FeatureOp` Events

The CAD pipeline already produces a list of CadQuery operations. We wrap each one into a streaming event:

```json
{ "event_type": "feature_op",
  "op_id": "op_03",
  "op_type": "extrude",
  "payload": {
    "profile": [[0,0],[20,0],[20,10],[0,10]],
    "direction": [0,0,1],
    "distance_mm": 5.0
  },
  "preview_glb_url": "/runs/run_abc/op_03.glb",
  "duration_target_ms": 380
}
```

The backend emits these one at a time, in order, over the existing WebSocket. Each event's GLB is the **incremental geometry up to and including that op** — pre-tessellated, Draco-compressed, typically 5-50KB.

### 5.2 The Frontend Effect

The client maintains a stack of mesh handles. On each `feature_op`:

1. **Sketch phase (0–80ms):** The op's profile is drawn as glowing cyan polylines on a transparent ground plane. Wireframe only, additive blending.
2. **Materialize phase (80–280ms):** The new GLB swaps in. A custom shader runs a noise-driven dissolve from cyan glow to titanium-white solid. Alpha sweeps 0 → 1 with a soft Gaussian falloff matched to the bbox.
3. **Settle phase (280–380ms):** Edge highlight pulse on the new feature; camera pans 2-3° toward the bbox center; previous features dim slightly to push focus forward.

Material: subsurface-scattered glass with a cyan rim light. Background: deep obsidian (dark) or cool titanium (light) — same scene, different LUTs.

A `op_complete` event closes each step; a final `build_complete` event triggers the camera to settle on the part's primary view, the rim light to fade, and the plan card to slide back in with a checkmark.

### 5.3 Why This Works

It is **honest** — the user sees the actual operations the agent chose, in the order they were chosen. It is **fast** — Draco-compressed incremental GLBs are tiny, so even on slow connections the build does not stall. It is **debuggable** — clicking any op_id rewinds the build to that frame, which is useful both as UX and as a verification tool.

There is no equivalent in Zoo, Onshape, or Fusion's AI features today.

---

## 6. UI/UX — Three Acts, Two Themes

### 6.1 Design Language

Distilled from the references the user named:

- **Apple Vision Pro** — depth, glass, real shadows, restraint
- **Linear** — monochrome by default, accent moments are rare and meaningful
- **Vercel v0** — prompt-first, big input, content emerges from conversation
- **Arc** — ambient color shifts, soft transitions, no sharp UI edges
- **Claude.ai** — editable artifacts beside the chat, not modal dialogs

Concretely:

- Type: **Outfit** (already chosen) for UI, **JetBrains Mono** for technical readouts (already chosen). One serif accent — **Source Serif** — for the plan card title only, to make it feel like a printed engineering drawing.
- Radii: 14px (already chosen) is right.
- Motion: every state change uses `cubic-bezier(0.22, 1, 0.36, 1)` with 240–380ms duration. Nothing snaps.
- Sound: optional UI sound on state transitions (off by default).

### 6.2 Light & Dark Tokens

Extend the existing `:root` palette with a `[data-theme="light"]` block and one accent stays consistent across themes (the cyan, slightly desaturated for light).

```
DARK (Obsidian)             LIGHT (Titanium)
--bg-canvas:   #06030C      #FAFAF7
--bg-panel:    #1A1033      #FFFFFF
--bg-glass:    rgba(255,255,255,0.03)  rgba(15,15,20,0.04)
--text-1:      #FAFAFA      #0F0F14
--text-2:      #9CA3AF      #5C5C66
--accent-1:    #00FFC3 (cyan)   #00B894 (teal)
--accent-2:    #6366F1 (indigo) #4F46E5 (indigo)
--border:      rgba(255,255,255,0.10)  rgba(15,15,20,0.08)
--blur:        blur(30px) saturate(200%)  same
```

Theme toggle lives top-right, sun/moon icon, smooth 240ms transition (no flash).

### 6.3 Act 1 — Intent

A near-empty screen with a centered prompt input. Soft ambient orbs (already there) drift behind. Below the input:

```
[ Design something          ] [ Make my CAD machinable     ]
[ Explain a part for class   ] [ Print this on my Bambu     ]
```

Four mode chips (Design / Manufacture / Tutor / 3D-Print). Drag-drop zone over the entire viewport accepts images, videos, STEP, STL.

When the user submits, the layout splits into Act 2 with an animated transition: the prompt input slides up to become the chat thread header.

### 6.4 Act 2 — Plan (the new act)

Two-column: left is conversation (current sidebar, polished), right is the **DesignPlan card**. The card looks like an engineering ticket:

```
┌────────────────────────────────────────────────────┐
│  Design Plan #1                              [edit] │
├────────────────────────────────────────────────────┤
│  Part         Spur gear, 20 teeth, module 2        │
│  Material     [Steel 1018] [Aluminum 6061] +       │  ← chip-editable
│  Dimensions   ⌀44 × 20 mm                          │
│  Process      3-axis CNC, 6061-T6 stock            │
│  Tolerance    ±0.05 mm                             │
│  ─────────────────                                 │
│  CAD Operations         (drag to reorder)          │
│  ① Sketch tooth profile           [view]           │
│  ② Revolve / pattern 20×          [view]           │
│  ③ Bore central hole ⌀12          [view]           │
│  ④ Add 6mm keyway                 [view]           │
│  ─────────────────                                 │
│  CAM Strategy           ▾                          │
│  Facing → Adaptive clear → 2D contour → Drill      │
│  Tool list: 6mm flat, 3mm flat, ⌀12 drill          │
├────────────────────────────────────────────────────┤
│   [ Looks good — build it →  ]   [ Keep editing ]  │
└────────────────────────────────────────────────────┘
```

Every chip is editable. Reorder operations with drag handles. Add or remove operations from a "+" menu populated from the skill catalog. The plan is the **contract**: build only starts when the user clicks the CTA.

Inline questions from the orchestrator appear as a chip row above the plan — never as separate chat messages, because that breaks reading flow.

### 6.5 Act 3 — Build

Plan card collapses into a status bar at the top. Hologram viewport takes the entire main column. A right-rail timeline (already present as `pipeline-flow`) tracks agent stages in real time:

```
INTENT    ●━━━━━━━━━━━●       0:02    parsed prompt + image
PLAN      ●━━━━━━━━━━━●       0:09    drafted, user approved
CAD       ●━━━━●━━━━━━●       0:18    op 3 of 7 → extrude
   ↳ candidate 1  ████░ 80%
   ↳ candidate 2  ██████ 100% (winner)
   ↳ candidate 3  ████░ 80%
VERIFY    ○ pending
CAM       ○ pending
```

A subtle reasoning panel at the bottom shows the orchestrator's current thought ("Selecting tool for keyway") in JetBrains Mono, fading messages out after 3s.

When the build completes, the plan card slides back as a "summary" with download buttons (STEP / STL / G-code / Plan PDF).

### 6.6 What This Replaces in the Current UI

| Today | Tomorrow |
|---|---|
| Single-question loop with no plan artifact | Editable `DesignPlan` card |
| Final STL plops in | Streaming `FeatureOp` build |
| Dark only | Dark + light, matched accents |
| Mode is implicit | Four explicit mode chips on intake |
| No project history | "Recents" rail at left edge of Intent screen |

---

## 7. Accuracy Validation (the prototype's reason to exist)

The user said: *"this is a prototype project to show that my idea can work properly so the first thing to make it working is tests of accuracy."* That is the right north star. The proposal includes a real test harness, not a vibes-based demo.

### 7.1 The 30-Part Reference Set

Curated parts with hand-modeled "ground-truth" STEP files. A representative sample:

**Mechanical (12):** spur gear, helical gear, bevel gear, shaft with keyway, stepped shaft, threaded rod (M10), hex bolt (M8×30), flange, bushing, bearing housing, coupling, lead screw nut.

**Structural (8):** L-bracket, T-bracket, lightweight bracket with pocket, wall mount, hinge plate, motor mount, gusset, end cap.

**Enclosures (5):** electronics box with lid, sealed enclosure with O-ring groove, heatsink with fins, vent grille, junction box.

**Print-Native (5):** parametric vase, calibration cube, knob with knurl, snap-fit clip, hinged lid.

### 7.2 Metrics

For each part, run prompt → CAD → compare to ground truth on:

1. **Dimensional accuracy** — bbox error, primary feature dimension errors (Open Cascade `ShapeAnalysis_Edge`).
2. **Topological match** — face count, edge count, hole count.
3. **Manufacturability** — min wall thickness, draft, undercuts (existing `validator.py`).
4. **CAM realism** — for parts with toolpaths: simulated cycle time within ±20% of CAM expert estimate, no collisions, surface finish RA target met.
5. **Round-trip stability** — STEP → re-import → identical hash.

### 7.3 The Dashboard

A `/tests/accuracy` route shows the current pass rate per category, per metric, with diff visualizations of any failing part. CI runs the full suite on every merge to `main` and posts the delta to the PR. This is what turns "prototype" into "evidence."

### 7.4 V1 Pass Bar

- ≥ 80% of mechanical parts within ±0.1mm dimensional accuracy.
- ≥ 90% of all parts manufacturable on at least one machine in the library.
- 100% of CAM outputs collision-free in simulation.
- Full suite under 30 minutes wall-clock.

If we hit those, the idea is proven. If we miss, the harness tells us exactly where.

---

## 8. Phased Build Plan

Each phase is roughly one week of focused work and ends with a demo-able state.

### Phase 1 — Backend Consolidation (week 1)
- Refactor 17 → 7 agent files per §2.8
- Add `DesignPlan` model + plan-patch protocol
- Add `FeatureOp` event stream from executor
- Wrap CAD kernel behind `BRepEngine` interface
- Move `flow_skills.py` content into `src/skills/` package
- All existing tests must still pass; add coverage for new plan patch endpoint

### Phase 2 — Camdy v2 UI Shell (week 2)
- Three-act layout (Intent / Plan / Build)
- Light + dark theme tokens, theme toggle
- DesignPlan card with chip-editing and drag-reorder
- Mode chips on intake; drag-drop zone for files
- Existing reasoning panel + pipeline timeline polished
- Mock backend events so the shell is demo-able without the new agents wired

### Phase 3 — Hologram Viewport (week 3)
- Server-side incremental GLB exports per `FeatureOp`
- Three.js progressive build with sketch → materialize → settle phases
- Custom shader (subsurface + cyan rim)
- op_id rewind/scrub control
- CAM toolpath sweep MP4 in verify stage

### Phase 4 — Accuracy Harness + CAM-Only Path (week 4)
- 30-part reference set with ground-truth STEPs
- Geometric diff metric pipeline
- `/tests/accuracy` dashboard
- CAM-only entry mode with STEP/STL upload
- Public demo build, deployment notes

After phase 4: take what we learned to a v1.1 with 5-axis support, GD&T export, and a Recents/Projects gallery.

---

## 9. What I Want To Push Back On

You asked me to be honest when I have a better idea. Three pushbacks:

1. **"Hologram" should be honest, not theatrical.** Showing every op exactly as the agent chose it is more impressive than a flashy effect, because debuggability *is* the wow factor for engineers. The visual polish is the wrapping; the substance is the truth that the user can scrub through the build and see why each op was chosen. I am proposing the polish, but the substance is non-negotiable.

2. **Do not add 5-axis CAM in v1 even if it would impress.** It triples the safety surface and we cannot validate it on the 30-part harness without a 5-axis machine in the library. Ship 3-axis CNC + FDM + SLA solid first, then expand. This is how Fusion did it; CloudNC did it; we should too.

3. **Do not build a custom CAD kernel.** CadQuery + OCCT is good enough for years. Time spent on a kernel is time not spent on accuracy and on the experience that wins users.

---

## 10. Open Questions for You

A. **Multi-LLM strategy.** I am defaulting to Gemini-only because of your ADC setup. Should the agent layer be model-agnostic from day one (so Claude or GPT can be ensembled later for benchmarking), or single-vendor for now to ship faster?

B. **Project gallery.** Worth it for v1? Adds maybe two days but makes the product feel like an app rather than a session. My instinct: yes, even minimal.

C. **5-axis stance confirmed?** I have it out of v1; want to confirm.

D. **Branding.** "Camdy" or "Project Camdy"? The internal docs use both. I'd pick **Camdy** for the user-facing product and "Project Camdy" only for internal engineering docs.

E. **Hosting plan.** Local-only for the prototype, or do we need a deployable version (Vercel + a Python worker on Cloud Run / Modal / Fly) by phase 4?

F. **Editable plan depth.** The plan card lets users edit material, dimensions, ops, tools. Do you want them able to edit *the CadQuery code itself* in an inline editor (advanced users), or keep it strictly chip-editable (everyone)? My instinct: chip-editable in v1, an "open code" reveal in v1.1.

---

## 11. What I Want From You Next

Pick any of these and we move:

- **"Approve the blueprint and start Phase 1"** — I begin the agent consolidation.
- **"Approve, but build the v2 UI shell first (Phase 2 before Phase 1)"** — gives you something to feel within a week, backend follows.
- **"Adjust X, Y, Z, then go"** — tell me which sections to revise.
- **"Answer questions in §10 and I'll re-issue the plan"** — I incorporate your answers and produce v1.1 of this blueprint.

I am ready to start the moment you decide.

---

*End of blueprint.*
