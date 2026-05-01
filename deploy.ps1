$ErrorActionPreference = "Stop"

# -- Config --
$GitHubHandle = "abdulhamidbatayhi123"
$RepoName     = "camdy"
$ServiceName  = "camdy-engine"
$Region       = "us-central1"
$Description  = "Multi-agent CAD/CAM pipeline with a measurable geometric-accuracy benchmark - 100% pass on a 9-part hand-authored suite, mean composite score 0.94."

# -- Helpers --
function Step($m) { Write-Host "`n=== $m ===" -ForegroundColor Cyan }
function Info($m) { Write-Host "    $m" -ForegroundColor Gray }
function Ok($m)   { Write-Host "    [ok] $m" -ForegroundColor Green }
function Die($m)  { Write-Host "    [fail] $m" -ForegroundColor Red; exit 1 }

# -- 1. Prerequisites --
Step "Checking prerequisites"
foreach ($cmd in @("git", "gcloud")) {
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
        Die "$cmd not found on PATH. Install it and re-run."
    }
    Ok "$cmd is on PATH"
}

$activeAccount = (gcloud auth list --filter="status:ACTIVE" --format="value(account)" 2>$null)
if (-not $activeAccount) { Die "gcloud not signed in. Run: gcloud auth login" }
Ok "gcloud signed in as $activeAccount"

$ProjectId = (gcloud config get-value project 2>$null)
if (-not $ProjectId -or $ProjectId -eq "(unset)" -or $ProjectId.Trim() -eq "") {
    Die "gcloud project not set. Run: gcloud projects list  then  gcloud config set project <ID>"
}
Ok "GCP project: $ProjectId"

# ADC check
$null = gcloud auth application-default print-access-token 2>$null
if ($LASTEXITCODE -ne 0) { Die "Application Default Credentials not set. Run: gcloud auth application-default login" }
Ok "Application Default Credentials configured"

# -- 2. Token prompt --
Step "Secrets"
$ghPatSecure = Read-Host "GitHub Personal Access Token (input hidden - paste then press Enter)" -AsSecureString
$bstr   = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($ghPatSecure)
$ghPat  = [System.Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr)
[System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) | Out-Null
if ($ghPat -notmatch "^ghp_") { Die "PAT doesn't start with 'ghp_' - looks wrong, aborting." }
Ok "GitHub PAT received"

# -- 3. Enable Cloud APIs --
Step "Enabling Cloud APIs (one-time)"
gcloud services enable run.googleapis.com aiplatform.googleapis.com cloudbuild.googleapis.com --project $ProjectId | Out-Null
Ok "APIs enabled"

# -- 4. Local git repo --
Step "Resetting local git repo"
if (Test-Path ".git") {
    Info "Removing existing .git/"
    Remove-Item -Recurse -Force .git
}
git init -b main | Out-Null
git config core.autocrlf false
git config user.email "abdulhamidbataihi@gmail.com"
git config user.name  "Abdulhamid Batayhi"
git add .
git commit -m "Initial commit - Camdy v1, 100% accuracy benchmark" | Out-Null
Ok "Local repo committed"

# -- 5. Create GitHub repo --
Step "Creating GitHub repo $GitHubHandle/$RepoName"
$body = @{
    name        = $RepoName
    description = $Description
    private     = $false
    auto_init   = $false
} | ConvertTo-Json
try {
    Invoke-RestMethod -Uri "https://api.github.com/user/repos" -Method POST -Headers @{ Authorization = "token $ghPat"; Accept = "application/vnd.github+json"; "User-Agent" = "camdy-deploy" } -Body $body -ContentType "application/json" -ErrorAction Stop | Out-Null
    Ok "Repo created"
} catch {
    $code = $_.Exception.Response.StatusCode.value__
    if ($code -eq 422) { Ok "Repo already exists, continuing safely" }
    elseif ($code -eq 401) { Die "GitHub PAT is invalid or revoked." }
    else { Die "GitHub API error ($code): $($_.Exception.Message)" }
}

# -- 6. Push main --
Step "Pushing main to GitHub"
$originAuth = "https://${GitHubHandle}:${ghPat}@github.com/${GitHubHandle}/${RepoName}.git"
$originBare = "https://github.com/${GitHubHandle}/${RepoName}.git"
# Removed the remote remove line that was crashing
git remote add origin $originAuth
git push -u origin main 2>&1 | ForEach-Object { Info "$_" }
git remote set-url origin $originBare
Ok "Pushed to $originBare"

# -- 7. Deploy backend to Cloud Run --
Step "Deploying backend to Cloud Run (this is the long part - ~5-8 min)"
$envVars = "AUTH_MODE=adc,GOOGLE_CLOUD_LOCATION=$Region,GOOGLE_CLOUD_PROJECT=$ProjectId,CAMDY_ALLOWED_ORIGINS=*"
gcloud run deploy $ServiceName --source . --region $Region --project $ProjectId --allow-unauthenticated --memory 2Gi --cpu 2 --timeout 900 --set-env-vars $envVars
if ($LASTEXITCODE -ne 0) { Die "Cloud Run deploy failed - see output above." }

$cloudRunUrl = (gcloud run services describe $ServiceName --region $Region --project $ProjectId --format="value(status.url)" 2>$null).Trim()
if (-not $cloudRunUrl) { Die "Could not read Cloud Run URL after deploy." }
Ok "Backend live: $cloudRunUrl"

# -- 8. Bake URL into web/config.js --
Step "Baking backend URL into web/config.js"
$configPath = "web/config.js"
(Get-Content $configPath) -replace 'window\.CAMDY_BACKEND_URL\s*=\s*".*?";?', ("window.CAMDY_BACKEND_URL = `"$cloudRunUrl`";") | Set-Content $configPath -Encoding UTF8
git add $configPath
git commit -m "Bake Cloud Run URL into web/config.js" | Out-Null

git remote set-url origin $originAuth
git push origin main 2>&1 | ForEach-Object { Info "$_" }
git remote set-url origin $originBare
Ok "config.js updated and pushed"

# -- 9. Publish frontend to gh-pages --
Step "Publishing frontend (web/) to gh-pages branch"
git remote set-url origin $originAuth
try {
    git subtree push --prefix web origin gh-pages 2>&1 | ForEach-Object { Info "$_" }
    Ok "gh-pages branch published"
} catch {
    Info "subtree push failed - falling back to orphan branch"
    git checkout --orphan gh-pages-tmp
    git rm -rf . | Out-Null
    Copy-Item -Recurse -Force web\* .
    git add .
    git commit -m "Publish frontend" | Out-Null
    git push origin gh-pages-tmp:gh-pages --force
    git checkout main
    try { git branch -D gh-pages-tmp 2>$null | Out-Null } catch {}
    Ok "gh-pages branch published (via orphan)"
}
git remote set-url origin $originBare

$pagesUrl = "https://${GitHubHandle}.github.io/${RepoName}/"

# -- 10. Done --
Step "Done"
Write-Host "`n  Repo:     https://github.com/${GitHubHandle}/${RepoName}" -ForegroundColor Green
Write-Host "  Backend:  $cloudRunUrl" -ForegroundColor Green
Write-Host "  Frontend: $pagesUrl`n" -ForegroundColor Green
Write-Host "  One last manual step:"
Write-Host "    Open https://github.com/${GitHubHandle}/${RepoName}/settings/pages"
Write-Host "    Source: 'Deploy from a branch' / Branch: 'gh-pages' / Folder: '/ (root)' / Save"
Write-Host "    Pages URL goes live ~1 minute later.`n"
Write-Host "  Smoke test (run after Pages is enabled):"
Write-Host "    curl $cloudRunUrl/tests/accuracy`n"