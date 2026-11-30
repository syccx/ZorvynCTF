# Desktop launcher entry: stop this checkout, clear stale Next.js output, then use the verified start flow.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $root 'zorvyn\.runtime-logs'
if (-not (Test-Path -LiteralPath $logs)) {
    New-Item -ItemType Directory -Path $logs -Force | Out-Null
}
. (Join-Path $PSScriptRoot 'project-processes.ps1')

try {
    Stop-ZorvynStack -Root $root | Out-Null

    $deadline = (Get-Date).AddSeconds(10)
    do {
        $remaining = @(Get-ZorvynStackProcesses -Root $root)
        if ($remaining.Count -eq 0) { break }
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    if ($remaining.Count -gt 0) {
        $ids = ($remaining | ForEach-Object { $_.ProcessId }) -join ', '
        throw "本项目进程未能在 10 秒内退出：$ids"
    }

    $webRoot = [IO.Path]::GetFullPath((Join-Path $root 'web'))
    $nextPath = [IO.Path]::GetFullPath((Join-Path $webRoot '.next'))
    if (-not $nextPath.StartsWith($webRoot.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
        throw "拒绝清理项目目录外的路径：$nextPath"
    }
    if (Test-Path -LiteralPath $nextPath) {
        Remove-Item -LiteralPath $nextPath -Recurse -Force
    }

    & (Join-Path $PSScriptRoot 'start-zorvynctf.ps1')
    Write-Host '重启完成，三项服务均通过启动检查。' -ForegroundColor Green
} catch {
    $message = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] restart failed: $($_.Exception.Message)"
    Add-Content -LiteralPath (Join-Path $logs 'restart-error.log') -Value $message -Encoding utf8
    Write-Warning $message
    exit 1
}
