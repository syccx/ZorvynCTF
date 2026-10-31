# CairnCTF 一键启动：server(8000) + dispatcher + web(3000)
# 用法：右键"使用 PowerShell 运行"，或在 PowerShell 中执行 .\start-cairnctf.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

function Test-Port([int]$Port) {
    return [bool](Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
}

# 已在跑的组件跳过，脚本可安全重复执行。
if (Test-Port 8000) {
    Write-Host "[skip] cairn-server 已在 8000 端口运行" -ForegroundColor DarkGray
} else {
    Start-Process powershell -ArgumentList "-NoExit", "-Command",
        "cd '$root\cairn'; .\.venv\Scripts\python.exe -m uvicorn cairn.server.app:app --host 127.0.0.1 --port 8000"
    Write-Host "[ok]   cairn-server  -> http://127.0.0.1:8000（新窗口）" -ForegroundColor Green
}

if (Get-Process cairn -ErrorAction SilentlyContinue) {
    Write-Host "[skip] dispatcher 已在运行" -ForegroundColor DarkGray
} else {
    Start-Process powershell -ArgumentList "-NoExit", "-Command",
        "cd '$root\cairn'; .\.venv\Scripts\cairn.exe dispatch --server http://127.0.0.1:8000"
    Write-Host "[ok]   dispatcher    -> 配置中心模式（新窗口）" -ForegroundColor Green
}

if (Test-Port 3000) {
    Write-Host "[skip] web 已在 3000 端口运行" -ForegroundColor DarkGray
} else {
    Start-Process powershell -ArgumentList "-NoExit", "-Command",
        "cd '$root\web'; pnpm dev"
    Write-Host "[ok]   web console   -> http://localhost:3000（新窗口，首次编译稍慢）" -ForegroundColor Green
}

Write-Host ""
Write-Host "全部就绪后打开 http://localhost:3000" -ForegroundColor Cyan
