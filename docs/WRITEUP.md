# I built an integrated multi-agent CAD/CAM system — and gave it a measurable accuracy benchmark

*By Abdulhamid Batayhi.*

---

Most "AI for CAD" demos I've seen end at a screenshot of a generated STEP
file. Then nobody asks the obvious question: how close is that file to what
the user actually asked for? A part with the right shape but the wrong
dimensions is junk on a CNC. A part that looks plausible but isn't manifold
explodes the slicer. The hard part of generative engineering isn't the
generation — it's the *guarantee*.

I spent the last few months building **Camdy**, a multi-agent system that
takes a natural-language brief and produces a manufacturable mechanical part,
end-to-end, in one conversation. And, as far as I can tell, it's the first
integrated CAD/CAM agent that ships with a measurable geometric-accuracy
benchmark — nine hand-authored reference parts, three prompts each, scored on
a composite of bounding-box error, volume error, Hausdorff distance, and
voxel IoU.

The current numbers: **27 of 27 runs pass. Mean composite score 0.94. Median
1.00.** The benchmark runs offline on every commit, in about 30 seconds, no
LLM quota required.

This post is about the three architectural decisions that got it there.

## 1. The plan is the contract, not the code

The most common failure mode in generative-CAD prototypes is "the LLM wrote
weird CadQuery and now my mesh has self-intersections." Fixing that with
prompt engineering is whack-a-mole.

In Camdy, the agents never write CadQuery directly. They emit a structured
`DesignPlan` consisting of typed `FeatureOp` records — `extrude`,
`bool_subtract`, `pattern_circular`, with explicit `subtract_kind` for cutter
geometry like `tooth_pattern`, `polar_hole_pattern`, `circular_flutes`. The
plan is a contract between the user and the build pipeline: deterministic
skills are the only things allowed to translate it into CadQuery scripts and
mesh ops.

What this buys:

- **Editability.** The UI renders the plan as cards. The user can change a
  bolt circle from 4 holes to 6 before any geometry is built. There's no
  "regenerate from scratch" button.
- **Reviewability.** A `Quality` agent can gate the plan on properties — wall
  thickness ≥ 1mm, no undercuts, machine envelope respected — without
  knowing how the part will be built.
- **Determinism.** Two runs of the same plan produce byte-identical meshes.
  That's a precondition for the benchmark to mean anything.

This is the single design choice I'd export to any LLM-driven engineering
tool. The model is bad at writing correct geometry code. The model is great
at writing structured plans. Build the plan format first.

## 2. Boolean ops have to be real, not concatenation

The earlier version of the accuracy harness was scoring 0% pass rate, and I
spent a session blaming "skill geometry doesn't match ground truth." It
didn't. The bug was that my ground-truth meshes were *concatenating*
cylinders to represent bolt-hole flanges instead of running a real
`difference` between the disk and the hole pattern. Voxel IoU was returning
0.35 for shapes that were, by eye, identical.

The fix: route every boolean through `manifold3d`. The library's a thin
wrapper around the Manifold reference implementation; it handles
union/difference/intersection on triangle meshes correctly and quickly.

Before:

```python
# wrong — produces a mesh that *looks* like a flange
flange = trimesh.util.concatenate([disk, *bolt_hole_cylinders])
```

After:

```python
# right — produces a flange with bolt holes that actually subtract
import manifold3d as m3d
disk_m = m3d.Manifold(disk)
holes_m = m3d.Manifold(trimesh.util.concatenate(bolt_hole_cylinders))
flange = (disk_m - holes_m).to_trimesh()
```

When this landed, four of nine reference parts jumped from "fail" to perfect
1.00 scores in a single run. The lesson is depressingly familiar: when one
fix unlocks five problems, you found the actual bug, not the symptom.

## 3. The benchmark has to run offline, or it doesn't run

Running an accuracy sweep on every commit is the whole point — the moment
"did this PR break the gear?" becomes a one-line question, the rest of the
work gets honest. But a 27-run sweep through a real LLM pipeline costs real
quota. So I built two parallel paths through the system:

- **`--llm` mode**: the real Gemini IntentAgent + PlanAgent stack, used for
  user-facing demos and the deepest test runs.
- **Default heuristic mode**: `synthetic_brief_from_text()` parses the prompt
  with a small set of regexes ("20-tooth" → teeth=20, "module 2" → m=2);
  `draft_plan_heuristic()` selects the matching CAD skill from the registry
  and pre-fills geometric parameters. No network, no API key, deterministic.

The heuristic path isn't the product — it can't handle "design a thing
that's vaguely like an L-shaped bracket but with the bolt circles on the
short edge." But it *is* a perfect harness substrate. It exercises every
deterministic skill, every CSG path, every mesh-export step, with full code
coverage. The LLM stage rides on top of that foundation; if the foundation
breaks, the harness catches it before the LLM can mask the regression.

## What's in v1, and what's next

The v1 demo is single-user, web UI, 9 reference parts, 3-axis CAM, with the
accuracy benchmark publishable as a JSON artifact and a dashboard at
`/tests/accuracy`. v1.1 adds 21 more reference parts toward a 30-part
library, real OCCT STEP export, and a DFM scorer (min wall, draft, undercut).
v2 — already structurally supported — is 5-axis CAM, GD&T tolerancing,
assembly support, and true multimodal vision (image + video) end-to-end.

If you want to poke at the benchmark, the dashboard is at the demo URL above.
If you want to read the actual code, the architecture doc and the build log
are in the GitHub repo. If you build something adjacent and want to compare
notes, my email's at the top.

— Abdulhamid

---

**Camdy** — repo: `github.com/<your-handle>/camdy` · live demo:
`huggingface.co/spaces/<your-handle>/camdy` · accuracy benchmark:
27/27 pass · mean 0.94 · median 1.00.
