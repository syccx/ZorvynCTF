# CairnCTF 一键启动：server(8000) + dispatcher + web(3000)
# 用法：右键"使用 PowerShell 运行"，或在 PowerShell 中执行 .\start-cairnctf.ps1
# 静默模式：后台进程不弹窗口，日志写 .runtime-logs\；已有组件跳过，可安全重复执行。
#   .\start-cairnctf.ps1            静默启动（默认）
#   .\start-cairnctf.ps1 -Visible   老方式：每组件一个可见窗口（调试用）
param([switch]$Visible)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $root "cairn\.runtime-logs"
if (-not (Test-Path $logs)) { New-Item -ItemType Directory -Path $logs | Out-Null }

function Test-Port([int]$Port) {
    return [bool](Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
}

if ($Visible) {
    # 老方式：可见窗口（用户要看日志时手动选）
    if (-not (Test-Port 8000)) {
        Start-Process powershell -ArgumentList "-NoExit", "-Command",
            "cd '$root\cairn'; .\.venv\Scripts\python.exe -m uvicorn cairn.server.app:app --host 127.0.0.1 --port 8000"
        Write-Host "[ok]   cairn-server  -> http://127.0.0.1:8000（新窗口）" -ForegroundColor Green
    } else { Write-Host "[skip] cairn-server 已在运行" -ForegroundColor DarkGray }
    if (-not (Get-Process cairn -ErrorAction SilentlyContinue)) {
        Start-Process powershell -ArgumentList "-NoExit", "-Command",
            "cd '$root\cairn'; .\.venv\Scripts\cairn.exe dispatch --server http://127.0.0.1:8000"
        Write-Host "[ok]   dispatcher    -> 配置中心模式（新窗口）" -ForegroundColor Green
    } else { Write-Host "[skip] dispatcher 已在运行" -ForegroundColor DarkGray }
    if (-not (Test-Port 3000)) {
        Start-Process powershell -ArgumentList "-NoExit", "-Command",
            "cd '$root\web'; pnpm dev"
        Write-Host "[ok]   web console   -> http://localhost:3000（新窗口）" -ForegroundColor Green
    } else { Write-Host "[skip] web 已在运行" -ForegroundColor DarkGray }
    exit 0
}

# ---- 静默模式：Hidden 窗口 + 输出重定向到日志文件 ----
$stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"

if (Test-Port 8000) {
    Write-Host "[skip] cairn-server 已在 8000 端口运行" -ForegroundColor DarkGray
} else {
    Start-Process -WindowStyle Hidden -FilePath "$root\cairn\.venv\Scripts\python.exe" `
        -ArgumentList "-X", "utf8", "-m", "uvicorn", "cairn.server.app:app", "--host", "127.0.0.1", "--port", "8000" `
        -WorkingDirectory "$root\cairn" `
        -RedirectStandardOutput "$logs\server.log" -RedirectStandardError "$logs\server-error.log"
    Write-Host "[ok]   cairn-server  -> http://127.0.0.1:8000（后台，日志 .runtime-logs\server*.log）" -ForegroundColor Green
}

if (Get-Process cairn -ErrorAction SilentlyContinue) {
    Write-Host "[skip] dispatcher 已在运行" -ForegroundColor DarkGray
} else {
    # dispatcher 自己写 .runtime-logs\dispatcher-error.log；stdout 少，也一并落文件便于排查
    Start-Process -WindowStyle Hidden -FilePath "$root\cairn\.venv\Scripts\cairn.exe" `
        -ArgumentList "dispatch", "--server", "http://127.0.0.1:8000" `
        -WorkingDirectory "$root\cairn" `
        -RedirectStandardOutput "$logs\dispatcher.log" -RedirectStandardError "$logs\dispatcher-error.log"
    Write-Host "[ok]   dispatcher    -> 配置中心模式（后台，日志 .runtime-logs\dispatcher*.log）" -ForegroundColor Green
}

if (Test-Port 3000) {
    Write-Host "[skip] web 已在 3000 端口运行" -ForegroundColor DarkGray
} else {
    # pnpm 是 .cmd 垫片，须以 cmd /c 起才能 Hidden；日志追加进 web.log
    Start-Process -WindowStyle Hidden -FilePath "cmd.exe" `
        -ArgumentList "/c", "cd /d ""$root\web"" && pnpm dev >> ""$logs\web.log"" 2>> ""$logs\web-error.log""" `
        -WorkingDirectory "$root\web"
    Write-Host "[ok]   web console   -> http://localhost:3000（后台，首次编译稍慢；日志 .runtime-logs\web*.log）" -ForegroundColor Green
}

Write-Host ""
Write-Host "全部就绪后打开 http://localhost:3000（停止：.\stop-cairnctf.ps1）" -ForegroundColor Cyan
