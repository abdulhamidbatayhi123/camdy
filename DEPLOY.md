# Camdy — Deploy Runbook

Three deploy targets, each independent. Pick whichever you want to ship first;
the recommended order is GitHub → Hugging Face Space (single demo URL) →
Cloud Run + GitHub Pages (split, more "production-shaped").

> **Heads-up on the partial `.git/` directory:** during local prep a
> sandboxed `git init` left a partial `.git/` folder that can't be cleaned
> from outside Windows. Before the first push, run this from PowerShell in
> the repo root:
>
> ```powershell
> Remove-Item -Recurse -Force .git
> git init -b main
> git config core.autocrlf false
> ```

---

## 0. Pre-flight (one time)

```powershell
cd C:\Users\abdulhamid batayhi\Desktop\cam-cad
git init -b main
git add .
git commit -m "Initial commit — Camdy v1, 100% accuracy benchmark"
```

Verify nothing sensitive is staged:

```powershell
git ls-files | Select-String -Pattern "\.env$|credentials|secret"
# (should print nothing)
```

---

## 1. GitHub

Create a new public repo at https://github.com/new (name: `camdy`).

```powershell
git remote add origin https://github.com/<your-handle>/camdy.git
git push -u origin main
```

The README is already polished. Once pushed, drop screenshots into
`docs/screenshots/` (filenames: `hologram.png`, `plan.png`, `accuracy.png`,
`run.png`) and they'll show up on the landing page.

---

## 2. Cloud Run (backend)

### 2.1. Prerequisites

- A Google Cloud project (free tier is fine — Camdy uses your student credit).
- `gcloud` CLI installed and authenticated:
  ```powershell
  gcloud auth login
  gcloud auth application-default login
  gcloud config set project <YOUR_PROJECT_ID>
  ```
- Vertex AI API enabled:
  ```powershell
  gcloud services enable run.googleapis.com aiplatform.googleapis.com
  ```

### 2.2. Build & deploy

The `Dockerfile` at the repo root is Cloud-Run-shaped — listens on `$PORT`,
single worker, native deps for CadQuery / trimesh / manifold3d preinstalled.

```powershell
gcloud run deploy camdy-engine `
  --source . `
  --region us-central1 `
  --allow-unauthenticated `
  --set-env-vars "AUTH_MODE=adc,GOOGLE_CLOUD_LOCATION=us-central1,GOOGLE_CLOUD_PROJECT=<YOUR_PROJECT_ID>" `
  --memory 2Gi `
  --cpu 2 `
  --timeout 900
```

Cloud Run will:
1. Upload the source.
2. Build the image via Cloud Build using the `Dockerfile`.
3. Push to Artifact Registry.
4. Deploy a revision and print a `https://camdy-engine-XXXXX.a.run.app` URL.

### 2.3. Verify

```powershell
$URL = "<the URL from the deploy output>"
curl "$URL/tests/accuracy"   # should return the dashboard HTML
curl -X POST "$URL/api/conversation/init" -H "Content-Type: application/json" -d "{}"
# → {"session_id":"sess_..."}
```

### 2.4. Cost note

Cloud Run charges per request and keeps the container idle-suspended between
runs. A demo getting <1k visits/month falls inside the free tier; the Vertex
AI calls are what consume the student credit, not the runtime.

---

## 3. GitHub Pages (frontend)

The frontend is a static `web/` directory. The only deploy-time concern is
telling it where the backend lives.

### 3.1. Set the backend URL

`web/config.js` exposes `window.CAMDY_BACKEND_URL`. For Pages, edit it to
point at the Cloud Run URL from step 2:

```js
// web/config.js
window.CAMDY_BACKEND_URL = "https://camdy-engine-XXXXX.a.run.app";
```

If `CAMDY_BACKEND_URL` is empty, `app.js` falls back to same-origin (the
local-dev path), so don't commit a hardcoded URL until deploy.

### 3.2. Publish

Easiest path: a dedicated `gh-pages` branch.

```powershell
# from main, after building
git checkout --orphan gh-pages
git rm -rf .
Copy-Item -Recurse -Force ..\cam-cad\web\* .   # adjust path
git add .
git commit -m "Publish frontend"
git push origin gh-pages
```

In the GitHub repo settings → Pages → source: `gh-pages` branch, root.

### 3.3. CORS

The Cloud Run backend currently has no CORS middleware. If GitHub Pages
serves the frontend from a different origin, add this to `src/server.py`:

```python
from fastapi.middleware.cors import CORSMiddleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["https://<your-handle>.github.io"],
    allow_methods=["*"],
    allow_headers=["*"],
)
```

Re-deploy Cloud Run after the change.

---

## 4. Hugging Face Space (single-URL demo)

This is the highest-leverage portfolio link: one URL, runs end-to-end, no
setup needed by a viewer.

```powershell
# Install the HF CLI once
pip install huggingface_hub
huggingface-cli login   # paste your write token

# Create the space
huggingface-cli repo create --type space --space_sdk docker camdy

# Push the repo as the space (using the docker SDK).
# We re-use the root Dockerfile; HF Spaces just needs the README header.
git remote add space https://huggingface.co/spaces/<your-handle>/camdy
git push space main
```

The `README.md` at the repo root has the HF Space frontmatter at the top of
[`hf_space/README.md`](hf_space/README.md) — copy that block to the top of
the root README *only when pushing to HF*; it tells HF the SDK is `docker`,
the app port is 8000, etc.

### 4.1. Vertex AI from a Space

Spaces don't have ADC. Use an API key:

1. In HF, set the Space secret `GEMINI_API_KEY=<your-key>`.
2. In the Space environment, also set:
   - `AUTH_MODE=api_key`
   - `ADC_FALLBACK_TO_API_KEY=true`

The Space environment is read by `src/config.py` automatically.

### 4.2. Resource bump

The free Space (CPU basic, 16GB RAM) is enough for the 9-part demo. If you
hit OOM during the harness run, upgrade to CPU upgrade.

---

## 5. Smoke test the published demo

Once any of the three is live:

```bash
curl <URL>/tests/accuracy | grep "100.0%"
# expect: a row with "100.0%" — confirms the dashboard reads accuracy_report.json
```

Then drive the UI manually:
1. Type "20-tooth spur gear, module 2".
2. Accept the plan.
3. Watch the hologram build.
4. Compare to `output/accuracy_report.json` for that part.

---

## 6. Update the README links

After all three are live, replace the `_pending deploy_` placeholders in
`README.md`'s **Live demo** table with the real URLs and push.

---

## Troubleshooting

**`gcloud run deploy --source .` fails with "image too large".**
The default Cloud Build image limit is 8 GB. Camdy's image is ~700 MB, so
this normally only fires if `output/` got committed. Check `.dockerignore`
includes `output`.

**Cloud Run cold start hangs.** Cold start time depends on `manifold3d` +
`pyrender` import overhead. Add `--min-instances 1` to keep one warm:

```powershell
gcloud run services update camdy-engine --min-instances 1
```

(This costs a few cents/day. Worth it for a demo URL.)

**Frontend can connect but WebSocket fails.** Cloud Run terminates idle
WebSocket connections at 60min by default; the `--timeout 900` in step 2.2
sets request timeout to 15min. For longer streams, use a managed WS gateway.

**HF Space build runs out of disk.** Add `--squash` is not exposed by HF; if
the layered image overflows, move `pip install` lines into a single `RUN`
and rebuild.
