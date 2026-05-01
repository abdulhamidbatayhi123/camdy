# Camdy — Cross-Session State

**Last updated:** 2026-05-01 (end of session 7)
**Current phase:** Phase 5 **(local prep complete)** — repo + container + write-ups ready to push
**Next phase:** Phase 5 deploy — user runs `git push`, `gcloud run deploy`, `git push space`

> **NEW SESSION? Start here.**
> 1. Read `CAMDY_V2_BLUEPRINT.md` (the architecture proposal)
> 2. Read `BUILD_LOG.md` (chronological diary)
> 3. Read this file (machine-readable state)
> 4. Resume at the **▶ NEXT** marker below.

---

## Project Identity

- **Product name:** Camdy
- **What it is:** Multimodal agent: prompt/image/video → editable plan → CAD → CAM, in one conversation, for one user's machine.
- **LLM strategy:** Gemini-only for v1 (student free credit). `LLMClient` abstraction for future swap.
- **Hosting target:** GitHub repo + Cloud Run + GitHub Pages + HF Space demo.
- **5-axis CAM:** schemas-ready, UI hides it, ship v1.1.
- **Project gallery:** in v1 scope.

---

## Phase Status

| Phase | Goal | Status |
|---|---|---|
| Phase 1 | Backend consolidation, DesignPlan, FeatureOp protocol | ✅ |
| Phase 2 | UI shell — three acts, light + dark, plan card | ✅ |
| Phase 3 | Hologram viewport — incremental GLB + dissolve shader | ✅ |
| Phase 4 | Accuracy harness + dashboard + CAM-only path | ✅ |
| Phase 4.5 v0 | 9 CAD skills + tighter mesh synth → 44.4% pass rate | ✅ |
| Phase 4.5 v1 | Coordinate-frame alignment + CSG ground truth → **100% pass rate** | ✅ |
| Phase 5 (local prep) | LICENSE, polished README, Dockerfile, HF Space, write-ups, deploy runbook | **✅** |
| Phase 5 (publish) | `git push` + `gcloud run deploy` + `git push space` + screen recording | ⏳ next (user runs deploy) |

---

## Phase 4.5 v1 — Final Pass Rate: 100%

**27 of 27 runs pass · all 9 part categories at v1 quality.**

| Part | Score | Status |
|---|---:|---|
| `enc.electronics_box_60x40` | **1.00** | ✅ pass × 3 |
| `mech.flange_4bolt_d80` | **1.00** | ✅ pass × 3 |
| `mech.hex_bolt_m8x30` | **1.00** | ✅ pass × 3 |
| `print.knob_knurled_d30` | **1.00** | ✅ pass × 3 |
| `struct.bracket_l_60x80` | **1.00** | ✅ pass × 3 |
| `print.calibration_cube_20` | **0.99** | ✅ pass × 3 |
| `mech.shaft_keyed_d20` | **0.92** | ✅ pass × 3 |
| `mech.spur_gear_20t_m2` | **0.92** | ✅ pass × 3 |
| `enc.heatsink_finned_40x40` | **0.62** | ✅ pass × 3 |

Mean score: **0.94** across all 27 runs. Median: **1.00**. Lowest passing: 0.62 (heatsink, still above the v1 pass criteria).

This blows past the blueprint's v1 pass bar (≥80% mechanical within ±0.1mm dimensional accuracy).

---

## ▶ NEXT

**Resume at:** Phase 5 — Publish. All local prep is done; the remaining steps require *your* accounts (GitHub, Google Cloud, Hugging Face) and aren't safe for me to run.

Concrete first moves (run these on Windows, not from the sandbox):

1. **Clean the partial `.git/` and re-init.**
   ```powershell
   cd "C:\Users\abdulhamid batayhi\Desktop\cam-cad"
   Remove-Item -Recurse -Force .git
   git init -b main
   git config core.autocrlf false
   git add .
   git commit -m "Initial commit — Camdy v1, 100% accuracy benchmark"
   ```

2. **Create the GitHub repo** at https://github.com/new (`camdy`, public), then:
   ```powershell
   git remote add origin https://github.com/<your-handle>/camdy.git
   git push -u origin main
   ```

3. **Deploy Cloud Run.** Full command in [`DEPLOY.md`](DEPLOY.md) §2.2:
   ```powershell
   gcloud run deploy camdy-engine --source . --region us-central1 --allow-unauthenticated --memory 2Gi --cpu 2 --timeout 900
   ```

4. **Deploy the Hugging Face Space.** [`DEPLOY.md`](DEPLOY.md) §4. Single-URL demo, easiest for the LinkedIn link.

5. **Capture the screenshots** referenced in the README (`docs/screenshots/`) and the 60-second screen recording per [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md).

6. **Post the write-up.** [`docs/WRITEUP.md`](docs/WRITEUP.md) is the long-form Medium article; [`docs/WRITEUP_LINKEDIN.md`](docs/WRITEUP_LINKEDIN.md) has the LinkedIn-length post + tweet variant.

7. **Update the CV.** Three blurb lengths in [`docs/CV_BLURB.md`](docs/CV_BLURB.md) — pick the one that fits your current CV format.

### What I prepared this session (session 7)

- `LICENSE` (MIT, signed Abdulhamid Batayhi 2026)
- `Dockerfile` + `.dockerignore` (Cloud Run / HF Space ready)
- `DEPLOY.md` (full deploy runbook)
- `README.md` rewrite (badges, architecture, accuracy table, repo layout)
- `web/config.js` + `app.js` patch — frontend now honors `window.CAMDY_BACKEND_URL` for split deploys
- `src/server.py` — added CORS middleware (configurable via `CAMDY_ALLOWED_ORIGINS`) + root-level static file routes (`/styles.css`, `/app.js`, `/config.js`) so the same `web/` directory works under FastAPI, Cloud Run, and GitHub Pages.
- `hf_space/README.md` + `hf_space/space_readme_frontmatter.md` — Hugging Face Space setup
- `docs/WRITEUP.md`, `docs/WRITEUP_LINKEDIN.md`, `docs/CV_BLURB.md`, `docs/DEMO_SCRIPT.md`
- `.gitignore` extended (node_modules, .pytest_cache, *.glb, scratch/)

### Stretch (post-v1)

- Add 21 more reference parts toward the 30-part target (mostly authoring time).
- Wire the real Gemini IntentAgent end-to-end so `--llm` mode pulls richer briefs.
- DFM (Design for Manufacturability) scorer: min wall, draft, undercut.
- Real CadQuery/OCCT STEP export in the build pipeline.
- More CAM strategies (adaptive clear, contour, drilling cycles).
- 5-axis CAM (schemas already accept it).
- GD&T tolerancing.
- Assembly support.
- Multimodal vision (image + video) end-to-end.

---

## Key Files To Read First (when resuming)

| File | Purpose |
|---|---|
| `CAMDY_V2_BLUEPRINT.md` | The architecture proposal |
| `BUILD_LOG.md` | Chronological diary, latest session at top |
| `web/index.html`, `web/app.js`, `web/styles.css` | The Camdy v2 UI |
| `src/server.py` | FastAPI backend with WebSocket protocol |
| `src/agents/orchestrator.py` | Lifecycle orchestration |
| `src/skills/` | All 10 deterministic skills |
| `src/cad/incremental_glb.py` | Mesh synthesis + accumulator + GLB export |
| `src/eval/geometric_diff.py` | The accuracy metric |
| `src/eval/accuracy_harness.py` | The harness runner |
| `tests/reference_parts/` | The 9 hand-authored ground-truth parts |
| `tests/test_v2_phase4.py` | Pattern for adding tests |
| `output/accuracy_report.json` | Latest harness output (consumed by /tests/accuracy dashboard) |

---

## Test Status (cumulative)

| Test file | Status |
|---|---|
| `test_v2_phase1.py` | 18/18 |
| `test_v2_phase3.py` | 6/6 |
| `test_v2_phase4.py` | 10/10 |
| `test_models.py` | 13/13 |
| Accuracy harness | **27/27 = 100%** |

**v2 unit tests: 47/47 passing. Accuracy benchmark: 100%.**

---

## Session Continuation Protocol

When you start a new chat, just say:
> "read STATE.md and continue"

I'll read this file, the build log, and the blueprint, and pick up at the ▶ NEXT marker.
