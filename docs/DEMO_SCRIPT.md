# Camdy — 60-Second Demo Script

A shot-by-shot recording plan for a silent, captioned screen recording. The
visuals carry it; no narration. Total target length: 55 - 60 seconds.

> **Recommended capture:** OBS Studio at 1920×1080, 60 fps, scroll-wheel
> smoothing on. Add captions in your editor of choice (DaVinci Resolve free
> tier is enough). Export as MP4 H.264 ≤ 10 MB so LinkedIn auto-plays it.

---

## Pre-flight checklist (do this before recording)

- [ ] `python -m src.server` running on port 8000.
- [ ] Browser zoomed to 110 % so text reads at 1080p.
- [ ] Dark theme selected (looks better on autoplay).
- [ ] `?mock=0` in the URL (use the real backend).
- [ ] `output/accuracy_report.json` is fresh (run the harness first).
- [ ] Mouse pointer visible, no IDE / Slack notifications.
- [ ] One blank `intentInput` ready, cursor blinking.

---

## Shot list

| # | Time | Visual | Caption (overlay) |
|--:|---:|---|---|
| 1 | 00:00 - 00:03 | Hard cut to landing screen, blank prompt, brand tag visible. | **Camdy** — *Prompt → editable plan → CAD → CAM, in one conversation.* |
| 2 | 00:03 - 00:08 | Type into the prompt: `20-tooth spur gear, module 2, 6mm bore`. Slight delay between keystrokes for readability. | (no caption — let the typing carry the moment) |
| 3 | 00:08 - 00:10 | Press Enter. Camera cut to plan card. | The agent drafts a plan. The user can edit it before any geometry is built. |
| 4 | 00:10 - 00:16 | Plan card visible. Cursor hovers over the `teeth: 20` field, briefly opens, closes without changing. Hover over `module: 2`. | Typed `FeatureOp` records — never raw CAD code. |
| 5 | 00:16 - 00:18 | Click **Accept plan**. | (no caption) |
| 6 | 00:18 - 00:32 | Hologram viewport. Mesh dissolves in feature-by-feature: cylinder → bore → tooth pattern. Op-stream rail ticks down on the right. | Deterministic skills build the part. CSG via manifold3d. |
| 7 | 00:32 - 00:36 | Final part. Slight orbit by hand (drag the OrbitControls). | One conversation. One manifest. One artifact. |
| 8 | 00:36 - 00:40 | Cut to a new tab → `localhost:8000/tests/accuracy`. Dashboard loads. | And here's how we know it works. |
| 9 | 00:40 - 00:50 | Slow scroll through the 9-part table, lingering on the four 1.00 rows. | 9 reference parts × 3 prompts = 27 runs. **27/27 pass.** |
|10 | 00:50 - 00:55 | Cut to the summary card: mean 0.94, median 1.00. | Mean composite score: **0.94**. Median: **1.00**. |
|11 | 00:55 - 01:00 | End card: Camdy logo + URLs. Hold for 4 seconds. | github.com/<your-handle>/camdy · live demo on Hugging Face |

Total: 60 s exactly.

---

## Caption styling

- Sans-serif, 36 - 44 pt, white with 2px black stroke. (System font is fine.)
- Captions sit at **bottom-center** for shots 1-7, **top-right** for shots 8-11
  (so they don't cover the dashboard rows).
- Fade in 80 ms, hold, fade out 120 ms. No animations beyond that — the
  hologram does the work.

---

## Export presets

| Target | Format | Notes |
|---|---|---|
| LinkedIn (autoplay loop) | MP4 H.264, 1080p, 8 Mbps, ≤ 10 MB | Mute the audio track entirely (LinkedIn auto-plays muted; with audio it pops a "tap to unmute" overlay that hurts the loop). |
| GitHub README (gif) | GIF or APNG, 800 px wide, 8 fps | Use ffmpeg `-vf "fps=8,scale=800:-1:flags=lanczos"`; expect ~6 MB. |
| Embed in `docs/` | MP4 same as LinkedIn | Reference from `README.md` and `WRITEUP.md`. |

---

## Common mistakes (don't make these)

- **Don't narrate.** The hologram + plan are the demo. Voice-over makes it
  feel salesy.
- **Don't speed up the build animation.** Camdy's per-feature dissolve is
  ~380 ms by default; let it breathe. If the build feels slow, that's
  honest — real CAD synth takes time.
- **Don't show the terminal.** Cut from browser to browser only.
- **Don't hide the "Disconnected" status.** If the WS drops, show it.
  Reviewers respect honesty more than a fake-perfect demo.

---

*Author:* Abdulhamid Batayhi · last revised 2026-05-01.
