# CairnCTF 一键重启（桌面图标入口调用）：停旧 → 清 .next → 静默拉起三件套
# 由 cairnctf-launcher.vbs 以隐藏窗口调用；重复点击安全（总是先停再启）。
$ErrorActionPreference = "SilentlyContinue"
$root = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $root "cairn\.runtime-logs"
if (-not (Test-Path $logs)) { New-Item -ItemType Directory -Path $logs | Out-Null }

function Test-Port([int]$Port) {
    return [bool](Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
}

# ---- 1) 停掉现有组件（与 stop-cairnctf.ps1 同一套判定）----
foreach ($port in 3000, 8000) {
    Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
}
Get-Process cairn -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.Id -Force }

# 等端口真正释放（最多 10s），避免新旧进程抢端口
for ($i = 0; $i -lt 20 -and (Test-Port 8000 -or Test-Port 3000); $i++) { Start-Sleep -Milliseconds 500 }

# ---- 2) 清 .next 残留（build 与 dev 共用 .next 导致的 500，重启时顺手清掉）----
Remove-Item -Recurse -Force (Join-Path $root "web\.next")

# ---- 3) 静默拉起三件套（Hidden 窗口 + 日志落盘，与 start-cairnctf.ps1 相同方式）----
Start-Process -WindowStyle Hidden -FilePath "$root\cairn\.venv\Scripts\python.exe" `
    -ArgumentList "-X", "utf8", "-m", "uvicorn", "cairn.server.app:app", "--host", "127.0.0.1", "--port", "8000" `
    -WorkingDirectory "$root\cairn" `
    -RedirectStandardOutput "$logs\server.log" -RedirectStandardError "$logs\server-error.log"

Start-Process -WindowStyle Hidden -FilePath "$root\cairn\.venv\Scripts\cairn.exe" `
    -ArgumentList "dispatch", "--server", "http://127.0.0.1:8000" `
    -WorkingDirectory "$root\cairn" `
    -RedirectStandardOutput "$logs\dispatcher.log" -RedirectStandardError "$logs\dispatcher-error.log"

# pnpm 是 .cmd 垫片，须以 cmd /c 起才能 Hidden；日志追加进 web.log
Start-Process -WindowStyle Hidden -FilePath "cmd.exe" `
    -ArgumentList "/c", "cd /d ""$root\web"" && pnpm dev >> ""$logs\web.log"" 2>> ""$logs\web-error.log""" `
    -WorkingDirectory "$root\web"
