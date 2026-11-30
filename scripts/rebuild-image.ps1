# Rebuild the CTF worker image with hygiene built in.
#
# Usage:
#   powershell -File scripts\rebuild-image.ps1               # full Kali image (zorvyn-kali:v1), keep old as :backup
#   powershell -File scripts\rebuild-image.ps1 -Slim         # slim image (ghcr.io/oritera/zorvyn-worker-container:latest)
#   powershell -File scripts\rebuild-image.ps1 -NoBackup     # skip :backup tag
#   powershell -File scripts\rebuild-image.ps1 -PruneCache   # prune BuildKit cache before build
param(
    [switch]$NoBackup,
    [switch]$PruneCache,
    [switch]$Slim,
    [string]$Image = ''
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
$ContainerDir = Join-Path $RepoRoot 'container'
if (-not (Test-Path -LiteralPath $ContainerDir)) {
    throw "Container build directory not found: $ContainerDir"
}

$Dockerfile = if ($Slim) { Join-Path $ContainerDir 'Dockerfile.slim' } else { Join-Path $ContainerDir 'Dockerfile' }
if (-not (Test-Path -LiteralPath $Dockerfile)) {
    throw "Dockerfile not found: $Dockerfile"
}

if (-not $Image) {
    $Image = if ($Slim) { 'ghcr.io/oritera/zorvyn-worker-container:latest' } else { 'zorvyn-kali:v1' }
}
$BackupTag = if ($Slim) { 'zorvyn-worker-slim:backup' } else { 'zorvyn-kali:backup' }

function Test-DockerUp {
    (docker version --format '{{.Server.Version}}' 2>$null) -and ($LASTEXITCODE -eq 0)
}

if (-not (Test-DockerUp)) {
    Write-Host 'Docker Engine not running - starting Docker Desktop...'
    $desktopExe = 'C:\Program Files\Docker\Docker\Docker Desktop.exe'
    if (Test-Path -LiteralPath $desktopExe) {
        Start-Process $desktopExe | Out-Null
    }
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 5
        if (Test-DockerUp) { break }
    }
    if (-not (Test-DockerUp)) { throw 'Docker Engine did not become ready.' }
}

$oldId = (docker images --format '{{.ID}}' --filter "reference=$Image" | Select-Object -First 1)
if ($oldId -and -not $NoBackup) {
    docker tag $Image $BackupTag
    Write-Host "[1/3] Old image kept as $BackupTag ($oldId)"
} else {
    Write-Host '[1/3] No existing image (or -NoBackup): skipping backup tag.'
}

if ($PruneCache) {
    Write-Host '[2/3] Pruning stale build cache (>24h)...'
    docker builder prune -f --filter 'until=24h' | Out-Null
} else {
    Write-Host '[2/3] Keeping BuildKit cache (pass -PruneCache to prune stale layers).'
}

Write-Host "[3/3] Building $Image from $Dockerfile..."
docker build --platform linux/amd64 -f $Dockerfile -t $Image $ContainerDir
if ($LASTEXITCODE -ne 0) {
    Write-Host "BUILD FAILED. Old image (if any) is untouched as $BackupTag." -ForegroundColor Red
    exit 1
}

$newId = (docker images --format '{{.ID}}' --filter "reference=$Image" | Select-Object -First 1)
if (-not $newId) {
    throw "Build reported success but image $Image was not found."
}
Write-Host "SUCCESS: $Image rebuilt ($oldId -> $newId)"
Write-Host 'When convenient, compact Docker VHDX to reclaim disk space.'
