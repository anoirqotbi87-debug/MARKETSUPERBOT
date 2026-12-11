<# 
.SYNOPSIS
    Starts the MARKETSUPERBOT Dashboard (Backend + Frontend)

.DESCRIPTION
    Launches the FastAPI backend on port 8000 and Vite frontend dev server on port 5173.
    The backend serves the WebSocket telemetry stream and REST API.
    The frontend provides the real-time trading dashboard UI.

.NOTES
    Requires: Python 3.11+, Node.js 18+, npm
    Dependencies installed automatically if missing.
#>

param(
    [switch]$SkipInstall,
    [switch]$BackendOnly,
    [switch]$FrontendOnly,
    [string]$ApiHost = "127.0.0.1",
    [int]$ApiPort = 8000,
    [int]$FrontendPort = 5173
)

$ErrorActionPreference = "Stop"
$PROJECT_ROOT = Split-Path -Parent $MyInvocation.MyCommand.Definition | Split-Path -Parent
Set-Location $PROJECT_ROOT

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "  MARKETSUPERBOT Dashboard Launcher" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host ""

function Check-Command($cmd, $name) {
    try {
        & $cmd --version 2>$null | Out-Null
        return $true
    } catch {
        Write-Warning "$name not found in PATH"
        return $false
    }
}

function Install-PythonDeps {
    Write-Host "Installing Python dependencies..." -ForegroundColor Yellow
    if (Test-Path "pyproject.toml") {
        pip install -e . --quiet
        if ($LASTEXITCODE -ne 0) {
            Write-Error "Failed to install Python dependencies"
            exit 1
        }
    }
    Write-Host "Python dependencies ready" -ForegroundColor Green
}

function Install-NodeDeps {
    Write-Host "Installing Node.js dependencies..." -ForegroundColor Yellow
    Set-Location "$PROJECT_ROOT/frontend"
    if (Test-Path "package.json") {
        npm install --prefer-offline --no-audit --no-fund 2>&1 | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Error "Failed to install Node.js dependencies"
            exit 1
        }
    }
    Set-Location $PROJECT_ROOT
    Write-Host "Node.js dependencies ready" -ForegroundColor Green
}

function Start-Backend {
    Write-Host "Starting FastAPI backend on http://$ApiHost:$ApiPort ..." -ForegroundColor Yellow
    $env:PYTHONPATH = "$PROJECT_ROOT/src"
    $backend = Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PROJECT_ROOT'; python -m uvicorn src.api.app:app --host $ApiHost --port $ApiPort --reload" -PassThru
    return $backend
}

function Start-Frontend {
    Write-Host "Starting Vite frontend on http://localhost:$FrontendPort ..." -ForegroundColor Yellow
    Set-Location "$PROJECT_ROOT/frontend"
    $frontend = Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$PROJECT_ROOT/frontend'; npm run dev -- --port $FrontendPort --host" -PassThru
    Set-Location $PROJECT_ROOT
    return $frontend
}

# Check prerequisites
$hasPython = Check-Command "python" "Python"
$hasNode = Check-Command "node" "Node.js"
$hasNpm = Check-Command "npm" "npm"

if (-not $hasPython -or -not $hasNode -or -not $hasNpm) {
    Write-Error "Missing prerequisites. Please install Python 3.11+, Node.js 18+, and npm."
    exit 1
}

# Install dependencies unless skipped
if (-not $SkipInstall) {
    Install-PythonDeps
    Install-NodeDeps
}

$processes = @()

try {
    if (-not $FrontendOnly) {
        $backendProc = Start-Backend
        $processes += $backendProc
        Start-Sleep 3
    }

    if (-not $BackendOnly) {
        $frontendProc = Start-Frontend
        $processes += $frontendProc
    }

    Write-Host ""
    Write-Host "==========================================" -ForegroundColor Green
    Write-Host "  Dashboard Started Successfully!" -ForegroundColor Green
    Write-Host "==========================================" -ForegroundColor Green
    Write-Host ""
    if (-not $FrontendOnly) {
        Write-Host "Backend API:      http://$ApiHost:$ApiPort" -ForegroundColor Cyan
        Write-Host "API Docs:         http://$ApiHost:$ApiPort/docs" -ForegroundColor Cyan
        Write-Host "WebSocket:        ws://$ApiHost:$ApiPort/ws/telemetry" -ForegroundColor Cyan
    }
    if (-not $BackendOnly) {
        Write-Host "Frontend Dashboard: http://localhost:$FrontendPort" -ForegroundColor Cyan
    }
    Write-Host ""
    Write-Host "Press Ctrl+C in this window to stop all services." -ForegroundColor Yellow
    Write-Host ""

    # Wait for processes
    while ($true) {
        $dead = $processes | Where-Object { $_.HasExited }
        if ($dead.Count -gt 0) {
            Write-Warning "A process has exited. Shutting down..."
            break
        }
        Start-Sleep 1
    }
}
finally {
    Write-Host "Stopping services..." -ForegroundColor Yellow
    foreach ($proc in $processes) {
        if (-not $proc.HasExited) {
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        }
    }
    Write-Host "All services stopped." -ForegroundColor Green
}