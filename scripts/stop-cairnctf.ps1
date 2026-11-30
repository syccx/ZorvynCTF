# Stop only processes verified as belonging to this Zorvyn checkout.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
. (Join-Path $PSScriptRoot 'project-processes.ps1')

$count = Stop-ZorvynStack -Root $root
if ($count -eq 0) {
    Write-Host '本项目当前没有可停止的服务。' -ForegroundColor DarkGray
} else {
    Write-Host "已请求停止本项目的 $count 个进程。" -ForegroundColor Green
}
