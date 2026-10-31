# CairnCTF 一键停止：停掉 web(3000)、server(8000)、dispatcher 与占用的 uvicorn/node
$root = Split-Path -Parent $PSScriptRoot

foreach ($port in 3000, 8000) {
    Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object {
            Write-Host "[stop] 端口 $port PID $($_.OwningProcess)" -ForegroundColor Yellow
            Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
        }
}

Get-Process cairn -ErrorAction SilentlyContinue |
    ForEach-Object {
        Write-Host "[stop] dispatcher PID $($_.Id)" -ForegroundColor Yellow
        Stop-Process -Id $_.Id -Force -ErrorAction SilentlyContinue
    }

Write-Host "已停止。" -ForegroundColor Green
