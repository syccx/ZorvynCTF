$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$dockerfile = Get-Content -Raw -Encoding utf8 (Join-Path $repo 'container\Dockerfile')
$compose = Get-Content -Raw -Encoding utf8 (Join-Path $repo 'docker-compose.yaml')
$start = Get-Content -Raw -Encoding utf8 (Join-Path $repo 'scripts\start-zorvynctf.ps1')
$stop = Get-Content -Raw -Encoding utf8 (Join-Path $repo 'scripts\stop-zorvynctf.ps1')
$restart = Get-Content -Raw -Encoding utf8 (Join-Path $repo 'scripts\restart-zorvynctf.ps1')
$dispatcher = Get-Content -Raw -Encoding utf8 (Join-Path $repo 'zorvyn\dispatcher-run.cmd')

if ($dockerfile -notmatch '(?s)installed=0;.*?if\s*\[\s*"\$installed"\s+-ne\s+1\s*\].*?exit\s+1') {
    throw 'Dockerfile must fail explicitly when all apt install attempts fail.'
}
if ($compose -notmatch '(?s)zorvyn-web:\s*build:\s*context:\s*\.\/web.*?args:\s*.*?NPM_REGISTRY:\s*\$\{NPM_REGISTRY:-https:\/\/registry\.npmmirror\.com\}') {
    throw 'zorvyn-web build must pass the NPM_REGISTRY Compose variable to its build arg.'
}
if ($start -notmatch 'dispatcher-run\.cmd' -or $start -match 'zorvyn\.exe.{0,30}dispatch') {
    throw 'Start script must use dispatcher-run.cmd and must not launch the zorvyn.exe shim.'
}
if ($start -notmatch '(?s)--app-dir.*zorvyn\\src' -or $dispatcher -notmatch 'sys\.path\.insert\(0, r''?%~dp0src') {
    throw 'Python launch commands must expose this checkout zorvyn\src path for safe process identification.'
}
if ($stop -notmatch 'Stop-ZorvynStack' -or $stop -match 'Get-NetTCPConnection.*?Stop-Process') {
    throw 'Stop script must use checkout-scoped process ownership checks.'
}
if ($restart -notmatch 'Stop-ZorvynStack' -or $restart -notmatch 'start-zorvynctf\.ps1') {
    throw 'Restart must use the ownership-aware stop and health-checked start flows.'
}

Write-Output 'build configuration tests passed'








