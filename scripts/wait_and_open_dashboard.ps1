<#
.SYNOPSIS
    Attend que le dashboard MARKETSUPERBOT reponde puis ouvre Chrome automatiquement.

.DESCRIPTION
    Utilise par START_SUPERBOT.bat et start_demo.bat. Interroge /health jusqu'a obtenir HTTP 200,
    puis lance Google Chrome sur l'URL du dashboard (ou le navigateur par defaut s'il est absent).
    Aucune cle API n'est demandee : le dashboard recupere son jeton de session locale via
    /api/local-session (restreint a la boucle locale cote backend).

.NOTES
    MSB_NO_BROWSER=1 : ne lance aucun navigateur (journalise seulement READY), utile pour les tests.
#>
param(
    [string]$Url = "http://127.0.0.1:8000/",
    [int]$TimeoutSec = 120,
    [string]$HealthUrl = ""
)

$ErrorActionPreference = "SilentlyContinue"

if (-not $HealthUrl) {
    $HealthUrl = ([uri]$Url).GetLeftPart([System.UriPartial]::Authority) + "/health"
}

$repoRoot = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $repoRoot "logs"
$logFile = Join-Path $logDir "launcher.log"

function Write-LauncherLog([string]$Message) {
    try {
        if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir -Force | Out-Null }
        $line = "{0} {1}" -f (Get-Date).ToString("yyyy-MM-dd HH:mm:ss"), $Message
        Add-Content -Path $logFile -Value $line -Encoding Ascii
    } catch { }
}

$deadline = (Get-Date).AddSeconds($TimeoutSec)
$ready = $false
while ((Get-Date) -lt $deadline) {
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Uri $HealthUrl -TimeoutSec 2
        if ($r.StatusCode -eq 200) { $ready = $true; break }
    } catch { }
    Start-Sleep -Milliseconds 500
}

if (-not $ready) {
    Write-LauncherLog "TIMEOUT dashboard non disponible: $HealthUrl"
    exit 1
}

if ($env:MSB_NO_BROWSER -eq "1") {
    Write-LauncherLog "READY (Chrome ignore: MSB_NO_BROWSER=1) $Url"
    exit 0
}

# Laisse le serveur finir d'exposer index.html et les assets avant d'ouvrir le navigateur.
Start-Sleep -Milliseconds 800

$candidates = @()
if ($env:ProgramFiles) { $candidates += (Join-Path $env:ProgramFiles "Google\Chrome\Application\chrome.exe") }
if (${env:ProgramFiles(x86)}) { $candidates += (Join-Path ${env:ProgramFiles(x86)} "Google\Chrome\Application\chrome.exe") }
if ($env:LOCALAPPDATA) { $candidates += (Join-Path $env:LOCALAPPDATA "Google\Chrome\Application\chrome.exe") }
$chrome = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1

try {
    if ($chrome) {
        # --new-window : ouvre une nouvelle fenetre sans fermer ni remplacer les fenetres Chrome existantes.
        Start-Process -FilePath $chrome -ArgumentList @("--new-window", $Url)
        Write-LauncherLog "READY Chrome lance: $Url ($chrome)"
    } else {
        Start-Process $Url
        Write-LauncherLog "READY navigateur par defaut lance: $Url"
    }
} catch {
    Write-LauncherLog ("ERREUR ouverture navigateur: " + $_.Exception.Message)
    exit 1
}
exit 0
