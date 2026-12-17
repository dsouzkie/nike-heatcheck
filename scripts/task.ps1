param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("up", "down", "data", "train", "eval", "test", "lint", "loadtest", "demo")]
    [string]$Task
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $RepoRoot "pipelines\.venv\Scripts\python.exe"

switch ($Task) {
    "up" {
        Push-Location $RepoRoot
        try { docker compose up -d } finally { Pop-Location }
    }
    "down" {
        Push-Location $RepoRoot
        try { docker compose down } finally { Pop-Location }
    }
    "data" {
        Push-Location $RepoRoot
        try {
            & $Python -m heatcheck_ml.ingest --raw-dir data/raw --out-dir data/curated --profile-out data/curated/profile.json
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally { Pop-Location }
    }
    "train" {
        Push-Location $RepoRoot
        try {
            & $Python -m heatcheck_ml.evaluate --n-trials 8
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally { Pop-Location }
    }
    "eval" {
        Push-Location $RepoRoot
        try {
            & $Python -m heatcheck_ml.check_regression --baseline metrics/baseline.json
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally { Pop-Location }
    }
    "test" {
        Push-Location $RepoRoot
        try {
            & $Python -m pytest pipelines/tests ml-service/tests
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally { Pop-Location }
        Push-Location (Join-Path $RepoRoot "core-api")
        try {
            & .\gradlew.bat test
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally { Pop-Location }
        Push-Location (Join-Path $RepoRoot "web")
        try {
            npm test
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally { Pop-Location }
    }
    "lint" {
        Push-Location $RepoRoot
        try {
            & $Python -m ruff check pipelines ml-service
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            & $Python -m ruff format --check pipelines ml-service
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            & $Python -m mypy --config-file pipelines/pyproject.toml pipelines/src ml-service/src
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally { Pop-Location }
        Push-Location (Join-Path $RepoRoot "core-api")
        try {
            & .\gradlew.bat spotlessCheck
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally { Pop-Location }
        Push-Location (Join-Path $RepoRoot "web")
        try {
            npm run lint
            if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
        } finally { Pop-Location }
    }
    "loadtest" { Write-Host "k6 load tests will be implemented in Phase 7." }
    "demo" { Write-Host "End-to-end demo script will be implemented in Phase 8." }
}
