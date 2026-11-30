# Zorvyn CTF 操作台一键启动：server(8000) + dispatcher + web(3000)
# 用法：右键"使用 PowerShell 运行"，或在 PowerShell 中执行 .\start-zorvynctf.ps1
# 静默模式：后台进程不弹窗口，日志写 .runtime-logs\；已有组件跳过，可安全重复执行。
#   .\start-zorvynctf.ps1            静默启动（默认）
#   .\start-zorvynctf.ps1 -Visible   老方式：每组件一个可见窗口（调试用）
param([switch]$Visible)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $root "zorvyn\.runtime-logs"
if (-not (Test-Path $logs)) { New-Item -ItemType Directory -Path $logs | Out-Null }
. (Join-Path $PSScriptRoot 'project-processes.ps1')

$venvPython = Join-Path $root 'zorvyn\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython)) {
    throw "未找到 Python 虚拟环境：$venvPython（请先在 zorvyn\ 目录执行 uv sync）"
}
if (-not (Get-Command pnpm -ErrorAction SilentlyContinue)) {
    throw "未找到 pnpm，请先安装 Node.js 与 pnpm。"
}
if (-not (Test-Path -LiteralPath (Join-Path $root 'web\node_modules'))) {
    throw "未找到 web\node_modules（请先在 web\ 目录执行 pnpm install）"
}

function Test-Port([int]$Port) {
    $connections = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
    if ($connections.Count -eq 0) { return $false }
    foreach ($connection in $connections) {
        $owned = Get-ZorvynOwnedProcess -Root $root -ProcessId ([int]$connection.OwningProcess)
        if (-not $owned) {
            throw "端口 $Port 被非本项目进程 PID $($connection.OwningProcess) 占用；请先确认该服务。"
        }
    }
    return $true
}

function Test-Dispatcher {
    return (@(Get-ZorvynStackProcesses -Root $root | Where-Object Role -eq 'dispatcher').Count -gt 0)
}

function Rotate-LogFile([string]$Path, [long]$MaxBytes = 10MB, [int]$Keep = 3) {
    if (-not (Test-Path -LiteralPath $Path)) { return }
    if ((Get-Item -LiteralPath $Path).Length -lt $MaxBytes) { return }
    $oldest = "$Path.$Keep"
    if (Test-Path -LiteralPath $oldest) { Remove-Item -LiteralPath $oldest -Force }
    for ($index = $Keep - 1; $index -ge 1; $index--) {
        $source = "$Path.$index"
        if (Test-Path -LiteralPath $source) { Move-Item -LiteralPath $source -Destination "$Path.$($index + 1)" -Force }
    }
    Move-Item -LiteralPath $Path -Destination "$Path.1" -Force
}

function Test-HttpReady([string]$Uri) {
    try {
        $response = Invoke-WebRequest -Uri $Uri -UseBasicParsing -TimeoutSec 3
        return ([int]$response.StatusCode -ge 200 -and [int]$response.StatusCode -lt 500)
    } catch {
        $response = $_.Exception.Response
        if ($response -and $response.StatusCode) {
            $status = [int]$response.StatusCode
            return ($status -ge 200 -and $status -lt 500)
        }
        return $false
    }
}

function Wait-HttpReady([string]$Uri, [int]$TimeoutSeconds, [string]$Name) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-HttpReady $Uri) { return $true }
        Start-Sleep -Seconds 1
    }
    throw "$Name 未在 $TimeoutSeconds 秒内通过 HTTP 健康检查：$Uri"
}

function Wait-DispatcherReady([int]$TimeoutSeconds = 30) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (Test-Dispatcher) {
            try {
                $resp = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/config/dispatcher-status' -UseBasicParsing -TimeoutSec 3
                $status = $resp.Content | ConvertFrom-Json
                if ($status.online) { return $true }
            } catch {
                # 等待 dispatcher 完成首次 /config/dispatch 拉取
            }
        }
        Start-Sleep -Milliseconds 500
    }
    throw "Dispatcher 未在 $TimeoutSeconds 秒内上报在线心跳；请检查 $logs\dispatcher-error.log"
}

function Start-VisiblePowerShell([string]$Command) {
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($Command))
    Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoExit', '-EncodedCommand', $encoded) | Out-Null
}

if ($Visible) {
    # 老方式：可见窗口（用户要看日志时手动选）
    if (-not (Test-Port 8000)) {
        $python = Join-Path $root 'zorvyn\.venv\Scripts\python.exe'
        $zorvyn = Join-Path $root 'zorvyn'
        $source = Join-Path $zorvyn 'src'
        $command = "Set-Location -LiteralPath '$($zorvyn.Replace("'", "''"))'; & '$($python.Replace("'", "''"))' -X utf8 -m uvicorn --app-dir '$($source.Replace("'", "''"))' zorvyn.server.app:app --host 127.0.0.1 --port 8000"
        Start-VisiblePowerShell $command
        Write-Host "[ok]   zorvyn-server  -> http://127.0.0.1:8000（新窗口）" -ForegroundColor Green
    } else { Write-Host "[skip] zorvyn-server 已在运行" -ForegroundColor DarkGray }
    Wait-HttpReady 'http://127.0.0.1:8000/projects' 120 'zorvyn-server'
    if (-not (Test-Dispatcher)) {
        Rotate-LogFile (Join-Path $logs 'dispatcher.log')
        Rotate-LogFile (Join-Path $logs 'dispatcher-error.log')
        $dispatcher = Join-Path $root 'zorvyn\dispatcher-run.cmd'
        $command = "& '$($dispatcher.Replace("'", "''"))'"
        Start-VisiblePowerShell $command
        Write-Host "[ok]   dispatcher    -> 配置中心模式（新窗口）" -ForegroundColor Green
    } else { Write-Host "[skip] dispatcher 已在运行" -ForegroundColor DarkGray }
    Wait-DispatcherReady
    if (-not (Test-Port 3000)) {
        $web = Join-Path $root 'web'
        $command = "Set-Location -LiteralPath '$($web.Replace("'", "''"))'; pnpm dev"
        Start-VisiblePowerShell $command
        Write-Host "[ok]   web console   -> http://localhost:3000（新窗口）" -ForegroundColor Green
    } else { Write-Host "[skip] web 已在运行" -ForegroundColor DarkGray }
    Wait-HttpReady 'http://127.0.0.1:3000/' 180 'web'
    Write-Host "服务健康检查通过：http://localhost:3000" -ForegroundColor Green
    return
}

# ---- 静默模式：Hidden 窗口 + 输出重定向到日志文件 ----

if (Test-Port 8000) {
    Wait-HttpReady 'http://127.0.0.1:8000/projects' 10 'zorvyn-server'
    Write-Host "[skip] zorvyn-server 已健康运行" -ForegroundColor DarkGray
} else {
    Rotate-LogFile (Join-Path $logs 'server.log')
    Rotate-LogFile (Join-Path $logs 'server-error.log')
    $sourceDir = Join-Path $root 'zorvyn\src'
    Start-Process -WindowStyle Hidden -FilePath $venvPython `
        -ArgumentList @("-X", "utf8", "-m", "uvicorn", "--app-dir", $sourceDir, "zorvyn.server.app:app", "--host", "127.0.0.1", "--port", "8000") `
        -WorkingDirectory "$root\zorvyn" `
        -RedirectStandardOutput "$logs\server.log" -RedirectStandardError "$logs\server-error.log"
    Write-Host "[ok]   zorvyn-server  -> http://127.0.0.1:8000（后台，日志 .runtime-logs\server*.log）" -ForegroundColor Green
    Wait-HttpReady 'http://127.0.0.1:8000/projects' 120 'zorvyn-server'
}

if (Test-Dispatcher) {
    Write-Host "[skip] dispatcher 已在运行" -ForegroundColor DarkGray
} else {
    # 由包装器调用可靠的 python -c 入口，并写入 dispatcher 日志。
    Rotate-LogFile (Join-Path $logs 'dispatcher.log')
    Rotate-LogFile (Join-Path $logs 'dispatcher-error.log')
    Start-Process -WindowStyle Hidden -FilePath (Join-Path $root 'zorvyn\dispatcher-run.cmd') `
        -WorkingDirectory (Join-Path $root 'zorvyn') | Out-Null
    Write-Host "[ok]   dispatcher    -> 配置中心模式（后台，日志 .runtime-logs\dispatcher*.log）" -ForegroundColor Green
    Wait-DispatcherReady
}

if (Test-Port 3000) {
    Wait-HttpReady 'http://127.0.0.1:3000/' 10 'web'
    Write-Host "[skip] web 已在 3000 端口运行" -ForegroundColor DarkGray
} else {
    # pnpm 是 .cmd 垫片，须以 cmd /c 起才能 Hidden；日志追加进 web.log
    Rotate-LogFile (Join-Path $logs 'web.log')
    Rotate-LogFile (Join-Path $logs 'web-error.log')
    Start-Process -WindowStyle Hidden -FilePath "cmd.exe" `
        -ArgumentList "/c", "cd /d ""$root\web"" && pnpm dev >> ""$logs\web.log"" 2>> ""$logs\web-error.log""" `
        -WorkingDirectory "$root\web"
    Write-Host "[ok]   web console   -> http://localhost:3000（后台，首次编译稍慢；日志 .runtime-logs\web*.log）" -ForegroundColor Green
    Wait-HttpReady 'http://127.0.0.1:3000/' 180 'web'
}

Write-Host ""
Write-Host "健康检查通过：http://localhost:3000（停止：.\stop-zorvynctf.ps1）" -ForegroundColor Cyan
