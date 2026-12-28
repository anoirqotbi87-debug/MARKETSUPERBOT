<#
.SYNOPSIS
    Safely synchronizes the local MARKETSUPERBOT checkout with origin/main,
    updates dependencies, ensures .env has a local API_ACCESS_TOKEN, and
    verifies tests, lint, and frontend build.

.DESCRIPTION
    Refuses to overwrite uncommitted local changes or diverged local commits.
    Never enables live trading flags and never prints secret values.

.PARAMETER SkipInstall
    Skip pip and npm dependency installation.

.PARAMETER SkipBuild
    Skip the frontend production build.

.PARAMETER SkipTests
    Skip pytest, Python compileall, and frontend ESLint checks.

.PARAMETER LaunchDemo
    After verification succeeds, launch the FastAPI dashboard in safe
    simulated demo mode (USE_FAKE_BROKER=true, DRY_RUN=true).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\sync_and_verify.ps1

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\sync_and_verify.ps1 -LaunchDemo
#>

param(
    [switch]$SkipInstall,
    [switch]$SkipBuild,
    [switch]$SkipTests,
    [switch]$LaunchDemo
)

$ErrorActionPreference = "Stop"
$PROJECT_ROOT = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $PROJECT_ROOT

function Require-Command([string]$Name) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Required command not found in PATH: $Name"
    }
}

function Ensure-EnvFile {
    $envPath = Join-Path $PROJECT_ROOT ".env"
    $examplePath = Join-Path $PROJECT_ROOT ".env.example"

    if (-not (Test-Path $envPath)) {
        if (-not (Test-Path $examplePath)) {
            Write-Warning ".env and .env.example are both missing; skipping .env setup."
            return
        }
        Copy-Item $examplePath $envPath
        Write-Host "[OK] Created .env from .env.example (safe defaults preserved)." -ForegroundColor Green
    }

    $lines = @(Get-Content -Path $envPath -Encoding UTF8)
    $tokenLineIndex = -1
    $currentToken = ""
    $liveWarnings = @()

    for ($i = 0; $i -lt $lines.Count; $i++) {
        $line = $lines[$i]
        if ($line -match '^\s*API_ACCESS_TOKEN\s*=(.*)$') {
            $tokenLineIndex = $i
            $currentToken = $Matches[1].Trim().Trim('"').Trim("'")
        } elseif ($line -match '^\s*(ALLOW_LIVE_TRADING|ALLOW_REAL_CENT_TRADING)\s*=\s*true\s*$') {
            $liveWarnings += $Matches[1]
        }
    }

    if ($currentToken.Length -lt 32) {
        $bytes = New-Object byte[] 32
        $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try {
            $rng.GetBytes($bytes)
        } finally {
            $rng.Dispose()
        }
        $generatedToken = -join ($bytes | ForEach-Object { $_.ToString("x2") })
        $newLine = "API_ACCESS_TOKEN=$generatedToken"

        if ($tokenLineIndex -ge 0) {
            $lines[$tokenLineIndex] = $newLine
        } else {
            $lines += $newLine
        }
        Set-Content -Path $envPath -Value $lines -Encoding UTF8
        Write-Host "[OK] Generated a random 64-char API_ACCESS_TOKEN in .env (value hidden)." -ForegroundColor Green
    } else {
        Write-Host "[OK] Existing API_ACCESS_TOKEN in .env meets length requirement (>= 32)." -ForegroundColor Green
    }

    if ($liveWarnings.Count -gt 0) {
        Write-Warning ("Live flags enabled in .env: " + ($liveWarnings -join ", ") + ". This script does not modify them.")
    }
}

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  MARKETSUPERBOT Sync & Verify" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "Repository: $PROJECT_ROOT"

Require-Command "git"
Require-Command "python"
Require-Command "node"
Require-Command "npm"

# 1. Refuse to touch a dirty working tree.
$dirty = git status --porcelain
if ($LASTEXITCODE -ne 0) {
    throw "git status failed."
}
if ($dirty) {
    Write-Host ""
    Write-Warning "Local uncommitted changes detected. Stopping without modifying your files."
    git status -sb
    git diff --stat
    Write-Host ""
    Write-Host "Review these changes (never commit .env or secrets), stash or commit them on a branch, then re-run this script." -ForegroundColor Yellow
    exit 1
}

# 2. Fetch and fast-forward main safely.
Write-Host "[1/5] Fetching origin..." -ForegroundColor Yellow
git fetch --all --prune
if ($LASTEXITCODE -ne 0) {
    throw "git fetch failed."
}

$currentBranch = (git rev-parse --abbrev-ref HEAD).Trim()
if ($currentBranch -ne "main") {
    $branchCounts = (git rev-list --left-right --count "HEAD...origin/main").Trim()
    Write-Host "Currently on branch '$currentBranch' (ahead/behind origin/main: $branchCounts)." -ForegroundColor Yellow
    Write-Host "Switching to 'main' (your branch '$currentBranch' is kept untouched)." -ForegroundColor Yellow
    git checkout main
    if ($LASTEXITCODE -ne 0) {
        throw "Could not switch to main."
    }
}

$counts = (git rev-list --left-right --count "HEAD...origin/main").Trim()
Write-Host "Local main ahead/behind origin/main: $counts"
git pull --ff-only origin main
if ($LASTEXITCODE -ne 0) {
    throw "Fast-forward pull failed because local main diverged from origin/main. Resolve manually before retrying."
}
Write-Host ("[OK] main is synced at " + (git rev-parse --short HEAD)) -ForegroundColor Green

# 3. Install dependencies.
if (-not $SkipInstall) {
    Write-Host "[2/5] Installing Python dependencies (.[dev,ml])..." -ForegroundColor Yellow
    python -m pip install --no-input -e ".[dev,ml]"
    if ($LASTEXITCODE -ne 0) {
        throw "Python dependency installation failed."
    }

    Write-Host "[2/5] Installing frontend dependencies (npm ci)..." -ForegroundColor Yellow
    npm --prefix frontend ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend dependency installation failed."
    }
} else {
    Write-Host "[2/5] Skipping dependency installation (-SkipInstall)." -ForegroundColor DarkGray
}

# 4. Ensure .env and API_ACCESS_TOKEN exist.
Write-Host "[3/5] Checking .env configuration..." -ForegroundColor Yellow
Ensure-EnvFile

# 5. Build frontend.
if (-not $SkipBuild) {
    Write-Host "[4/5] Building frontend..." -ForegroundColor Yellow
    npm --prefix frontend run build
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend build failed."
    }
} else {
    Write-Host "[4/5] Skipping frontend build (-SkipBuild)." -ForegroundColor DarkGray
}

# 6. Run tests and lint.
if (-not $SkipTests) {
    Write-Host "[5/5] Running pytest, compileall, and frontend lint..." -ForegroundColor Yellow
    $prevEnv = @{
        USE_FAKE_BROKER = $env:USE_FAKE_BROKER
        OPENBLAS_NUM_THREADS = $env:OPENBLAS_NUM_THREADS
        OMP_NUM_THREADS = $env:OMP_NUM_THREADS
        MKL_NUM_THREADS = $env:MKL_NUM_THREADS
    }
    try {
        $env:USE_FAKE_BROKER = "true"
        $env:OPENBLAS_NUM_THREADS = "1"
        $env:OMP_NUM_THREADS = "1"
        $env:MKL_NUM_THREADS = "1"

        python -m pytest -q
        if ($LASTEXITCODE -ne 0) {
            throw "pytest failed."
        }

        python -m compileall -q src scripts tests
        if ($LASTEXITCODE -ne 0) {
            throw "compileall failed."
        }
    } finally {
        foreach ($key in $prevEnv.Keys) {
            if ($null -eq $prevEnv[$key]) {
                Remove-Item "Env:$key" -ErrorAction SilentlyContinue
            } else {
                Set-Item "Env:$key" $prevEnv[$key]
            }
        }
    }

    npm --prefix frontend run lint
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend lint failed."
    }
} else {
    Write-Host "[5/5] Skipping verification checks (-SkipTests)." -ForegroundColor DarkGray
}

Write-Host ""
Write-Host "==========================================" -ForegroundColor Green
Write-Host "  Sync & Verify Complete!" -ForegroundColor Green
Write-Host "==========================================" -ForegroundColor Green

if ($LaunchDemo) {
    Write-Host "Launching dashboard in SAFE SIMULATED DEMO mode (USE_FAKE_BROKER=true, DRY_RUN=true)..." -ForegroundColor Cyan
    Write-Host "Open http://127.0.0.1:8000/ (use API_ACCESS_TOKEN from your local .env when prompted)." -ForegroundColor Cyan
    $env:USE_FAKE_BROKER = "true"
    $env:DRY_RUN = "true"
    python -m uvicorn src.api.app:app --host 127.0.0.1 --port 8000
}
