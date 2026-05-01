---
title: Camdy
emoji: 🛠️
colorFrom: indigo
colorTo: pink
sdk: docker
app_port: 8000
pinned: true
license: mit
short_description: Prompt → editable plan → CAD → CAM, in one conversation.
---

# Camdy — Hugging Face Space

This Space hosts the Camdy demo end-to-end: the FastAPI backend and the
static frontend run in a single Docker container, behind one URL.

## How this Space is built

The Space uses the **Docker SDK** and reuses the project root `Dockerfile`. To
deploy this Space:

1. From the repo root, push to the Space remote:
   ```bash
   huggingface-cli repo create --type space --space_sdk docker camdy
   git remote add space https://huggingface.co/spaces/<your-handle>/camdy
   git push space main
   ```

2. Copy the YAML frontmatter at the top of *this* file into the FIRST lines of
   the repo-root `README.md` before pushing — HF Spaces reads its config from
   the root README's frontmatter.

3. Set Space **secrets** (Settings → Variables and secrets):
   - `GEMINI_API_KEY` → your Gemini API key
   - `AUTH_MODE=api_key`
   - `ADC_FALLBACK_TO_API_KEY=true`
   - `CAMDY_ALLOWED_ORIGINS=*` (or your specific domain)

4. The Space will build the Docker image and start the container. The first
   build is ~5 minutes; subsequent builds are cached.

## Why a single container

Camdy stores per-session state in process-local dicts (`manifests`, `plans`).
A two-service split (frontend on Pages + backend on Cloud Run) is fine, but a
single-container Space is the simplest portfolio link: one URL, no CORS, no
cold-start chain.

## Resource sizing

The free CPU basic tier (16 GB RAM) handles the 9-part demo and the
accuracy harness. If you hit OOM during voxel-IoU computation on the
heatsink part, upgrade to **CPU upgrade**.

## Health check

After the Space comes online:

- `https://<your-handle>-camdy.hf.space/` — UI loads
- `https://<your-handle>-camdy.hf.space/tests/accuracy` — dashboard with 100% pass row
- `https://<your-handle>-camdy.hf.space/api/conversation/init` (POST) — returns a `session_id`

## License

MIT — see [LICENSE](../LICENSE).
