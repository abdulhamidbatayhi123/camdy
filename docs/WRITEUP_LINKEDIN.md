# LinkedIn-length post (≈ 1,300 chars, fits the LinkedIn long-form limit)

I built the first integrated multi-agent CAD/CAM system I'm aware of that
ships with a measurable geometric-accuracy benchmark.

It's called Camdy. You type what you want. A multi-agent pipeline drafts an
editable engineering plan. You accept or tweak it. Deterministic skills build
the part voxel-by-voxel in a hologram viewport, and the same skills emit
collision-checked G-code on the way out.

The number that matters: against nine hand-authored reference parts, three
prompts each (27 runs total), the system hits **100% pass rate, mean
composite score 0.94, median 1.00.** The harness runs offline in 30 seconds,
on every commit.

Three decisions that got it there:

→ The plan is the contract, not the code. Agents emit typed `FeatureOp`
records, never raw CadQuery. The user edits the plan; deterministic skills
turn it into geometry. No "AI wrote weird code" failure mode.

→ Boolean ops are real CSG via manifold3d. Mesh concatenation lies; a real
`difference` doesn't. Switching to true CSG took four parts from failing to
perfect 1.00 scores in a single session.

→ The benchmark runs offline. A heuristic intent + plan path runs the entire
pipeline with no LLM, no network, no quota. The Gemini path rides on top of
the same skills, so the harness catches regressions before the LLM can mask
them.

Stack: Python · FastAPI · Vertex AI Gemini · CadQuery · manifold3d · trimesh
· three.js. Repo, demo, and write-up linked below.

#GenerativeAI #CAD #CAM #Manufacturing #LLM #SoftwareEngineering

---

# Tweet-length variant (≈ 280 chars)

Built Camdy: prompt → editable plan → CAD → CAM, in one conversation. First
multi-agent CAD/CAM system I know of with a real accuracy benchmark — 100%
pass on a 9-part suite, mean composite score 0.94. Plan-as-contract, real
CSG, offline-first eval. Demo + repo:

---

# Subject lines (for the email / DM version)

- "Built Camdy: prompt → CAD → CAM, with a real accuracy benchmark."
- "100% pass on a 9-part CAD benchmark. Here's how the agent does it."
- "What I learned shipping a multi-agent CAD/CAM pipeline that has to be right."

---

*Sign-off:* — Abdulhamid Batayhi
