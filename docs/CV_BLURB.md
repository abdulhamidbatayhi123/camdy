# CV / Resume Blurbs

Pick the version that fits the slot. All three are factual; the variants
differ in length, not in claim.

---

## Project headline (for the project list / portfolio section)

**Camdy — Multi-agent CAD/CAM pipeline with a measurable accuracy benchmark**
*Python, FastAPI, Vertex AI Gemini, CadQuery, manifold3d, three.js — 2026*

> Designed and built an end-to-end multi-agent system that turns a natural-
> language brief into a manufacturable mechanical part with collision-checked
> G-code. First integrated CAD/CAM agent I am aware of that ships with a
> measurable geometric-accuracy benchmark — **100% pass rate (27/27 runs)
> on a 9-part hand-authored suite, mean composite score 0.94, median 1.00.**

---

## Three-bullet variant (for a CV bullet list)

- Architected a multi-agent pipeline (Orchestrator + Architect + Quality +
  Manufacturing) that turns natural-language briefs into manufacturable
  mechanical parts with collision-checked G-code; agents emit typed
  `FeatureOp` plans rather than raw CAD code, eliminating "AI wrote bad
  geometry" failure modes.
- Built and shipped a 9-part geometric-accuracy benchmark (bbox / volume /
  Hausdorff / voxel-IoU composite) that runs offline in 30 seconds on every
  commit; achieved **100% pass rate, mean score 0.94, median 1.00** —
  surpassed the v1 target of ≥80% mechanical accuracy within ±0.1mm.
- Engineered the boolean-ops layer on `manifold3d` for real CSG (union /
  difference / intersection); single integration unlocked 5 of 9 reference
  parts to perfect-score in one session.

---

## One-liner (for a "selected projects" list)

> **Camdy (2026).** Multi-agent CAD/CAM pipeline; 100% pass on a 9-part
> geometric-accuracy benchmark (mean 0.94). Python, FastAPI, Gemini, CadQuery,
> three.js. *Links: repo, demo, write-up.*

---

## Cover-letter / interview elevator pitch (≈ 90 seconds spoken)

> The thing I'm proudest of recently is Camdy. It's a multi-agent system that
> takes a natural-language brief — "20-tooth spur gear, module 2, 6mm bore" —
> and produces a manufacturable mechanical part with collision-checked
> G-code, all in one conversation. The hard part wasn't generating code; it
> was *measuring* whether the output was right. So I built a 9-part
> hand-authored accuracy benchmark — bounding-box error, volume error,
> Hausdorff distance, voxel IoU — and tightened the pipeline until it hit
> 100% pass rate, mean composite score 0.94. The architectural moves that
> mattered: agents emit a typed `DesignPlan` instead of raw CAD code,
> boolean ops go through real CSG via manifold3d, and the harness has a
> deterministic offline path so I can run a 27-run sweep on every commit
> without spending LLM quota. It's the first integrated CAD/CAM agent I'm
> aware of with that kind of measurable guarantee.

---

## Phrasing notes (don't say in interviews)

- Keep "first I'm aware of" — it's defensible.
- Avoid "first ever" or "world-first." You can't prove the negative.
- The composite-score metric (0.94 mean) is more honest than "100% pass" alone — quote both.
- If asked the benchmark size: 9 parts, 3 prompts each, 27 runs. The benchmark scales additively and the v1.1 target is 30 parts.

---

*Author:* Abdulhamid Batayhi · `abdulhamidbataihi@gmail.com`
