function Get-ZorvynProcessRole {
    param(
        [Parameter(Mandatory)][string]$Root,
        [Parameter(Mandatory)]$Process,
        [object[]]$Processes = @()
    )
    $rootPath = [IO.Path]::GetFullPath($Root).TrimEnd('\')
    $name = [string]$Process.Name
    $commandLine = [string]$Process.CommandLine
    $zorvynPath = Join-Path $rootPath 'zorvyn'
    $zorvynSrcPath = [IO.Path]::GetFullPath((Join-Path $zorvynPath 'src'))
    $venvPythonPath = [IO.Path]::GetFullPath((Join-Path $zorvynPath '.venv\Scripts\python.exe'))
    $dispatcherPath = [IO.Path]::GetFullPath((Join-Path $zorvynPath 'dispatcher-run.cmd'))
    $webPath = [IO.Path]::GetFullPath((Join-Path $rootPath 'web'))
    $dispatcherPattern = '(?i)' + [regex]::Escape($dispatcherPath) + '(?=$|[\s"''])'
    $zorvynSrcPattern = '(?i)' + [regex]::Escape($zorvynSrcPath) + '(?=$|[\\/\s' + [char]34 + [char]39 + '])'
    $webPathPattern = '(?i)' + [regex]::Escape($webPath) + '(?=$|[\\/\s' + [char]34 + '])'
    $webPrefixPattern = '(?i)' + [regex]::Escape($webPath.TrimEnd('\') + '\')

    if ($name -ieq 'cmd.exe' -and $commandLine -and
        $commandLine -match $dispatcherPattern) {
        return 'dispatcher'
    }
    if ($name -ieq 'cmd.exe' -and $commandLine -and
        $commandLine -match $webPathPattern -and
        $commandLine -match '(?i)pnpm\s+dev') {
        return 'web'
    }
    if ($name -ieq 'python.exe') {
        $serverInvocation = $commandLine -match '(?i)uvicorn' -and
                            $commandLine -match '(?i)zorvyn\.server\.app:app' -and
                            $commandLine -match '(?i)--port\s+8000'
        $dispatcherInvocation = $commandLine -match '(?i)zorvyn\.cli' -and
                                $commandLine -match '(?i)dispatch'
        $hasCheckoutSource = $commandLine -match $zorvynSrcPattern
        $executablePath = [string]$Process.ExecutablePath
        $isProjectVenvPython = $false
        if ($executablePath) {
            $isProjectVenvPython = [IO.Path]::GetFullPath($executablePath).Equals(
                $venvPythonPath, [StringComparison]::OrdinalIgnoreCase)
        }
        $parent = $Processes | Where-Object {
            [int]$_.ProcessId -eq [int]$Process.ParentProcessId
        } | Select-Object -First 1
        $parentCommand = if ($parent) { [string]$parent.CommandLine } else { '' }
        $parentIsVenvPython = $false
        if ($parent -and [string]$parent.Name -ieq 'python.exe' -and [string]$parent.ExecutablePath) {
            $parentIsVenvPython = [IO.Path]::GetFullPath([string]$parent.ExecutablePath).Equals(
                $venvPythonPath, [StringComparison]::OrdinalIgnoreCase)
        }
        $parentIsDispatcherWrapper = $parent -and [string]$parent.Name -ieq 'cmd.exe' -and
                                     $parentCommand -match $dispatcherPattern

        # Keep direct checkout-venv launchers classifiable, including legacy uv
        # re-exec parents. Managed-runtime children require an exact parent
        # launcher/wrapper from this checkout and a matching service invocation.
        if ($isProjectVenvPython) {
            if ($serverInvocation) { return 'server' }
            if ($dispatcherInvocation -and $hasCheckoutSource -and
                $commandLine -match '(?i)sys\.path\.insert') { return 'dispatcher' }
        }
        if ($serverInvocation -and $parentIsVenvPython -and
            $parentCommand -match '(?i)uvicorn' -and
            $parentCommand -match '(?i)zorvyn\.server\.app:app' -and
            $parentCommand -match '(?i)--port\s+8000') {
            return 'server'
        }
        if ($dispatcherInvocation -and $hasCheckoutSource -and
            $commandLine -match '(?i)sys\.path\.insert' -and
            ($parentIsDispatcherWrapper -or
             ($parentIsVenvPython -and $parentCommand -match $zorvynSrcPattern -and
              $parentCommand -match '(?i)dispatch'))) {
            return 'dispatcher'
        }
        return $null
    }
    if ($name -ieq 'node.exe' -and $commandLine -and $commandLine -match $webPrefixPattern) {
        $hasOtherPort = $commandLine -match '(?i)(?:-p|--port)\s*=?\s*(\d+)' -and $Matches[1] -ne '3000'
        $nextCli = $commandLine -match '(?i)node_modules[\\/]next[\\/]dist[\\/]bin[\\/]next' -and
                   $commandLine -match '(?i)\b(dev|start)\b' -and
                   -not $hasOtherPort
        $nextServer = $commandLine -match '(?i)node_modules[\\/]next[\\/]dist[\\/]server[\\/]lib[\\/]start-server\.js'
        if ($nextCli -or $nextServer) { return 'web' }
    }
    return $null
}

function Get-ZorvynOwnedProcess {
    param([Parameter(Mandatory)][string]$Root, [Parameter(Mandatory)][int]$ProcessId)
    $processes = @(Get-CimInstance Win32_Process -ErrorAction Stop)
    $process = $processes | Where-Object { [int]$_.ProcessId -eq $ProcessId } | Select-Object -First 1
    if (-not $process) { return $null }
    $role = Get-ZorvynProcessRole -Root $Root -Process $process -Processes $processes
    if (-not $role) { return $null }
    return [pscustomobject]@{ ProcessId = [int]$process.ProcessId; Role = $role; Name = [string]$process.Name }
}

function Get-ZorvynStackProcesses {
    param([Parameter(Mandatory)][string]$Root)
    $processes = @(Get-CimInstance Win32_Process -ErrorAction Stop)
    foreach ($process in $processes) {
        $role = Get-ZorvynProcessRole -Root $Root -Process $process -Processes $processes
        if ($role) {
            [pscustomobject]@{ ProcessId = [int]$process.ProcessId; Role = $role; Name = [string]$process.Name }
        }
    }
}

function Stop-ZorvynStack {
    param([Parameter(Mandatory)][string]$Root, [int[]]$Ports = @(3000, 8000))
    $rootPath = [IO.Path]::GetFullPath($Root)
    $stopped = @{}
    foreach ($port in $Ports) {
        $connections = @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
        foreach ($connection in $connections) {
            $processId = [int]$connection.OwningProcess
            if ($stopped.ContainsKey($processId)) { continue }
            $owned = Get-ZorvynOwnedProcess -Root $rootPath -ProcessId $processId
            if (-not $owned) {
                Write-Warning "端口 $port 由非本项目进程 PID $processId 占用；跳过该进程。"
                continue
            }
            Write-Host ('[stop] {0} PID {1} (port {2})' -f $owned.Role, $processId, $port) -ForegroundColor Yellow
            Stop-Process -Id $processId -Force -ErrorAction Stop
            $stopped[$processId] = $true
        }
    }
    foreach ($process in @(Get-ZorvynStackProcesses -Root $rootPath)) {
        if ($stopped.ContainsKey($process.ProcessId)) { continue }
        Write-Host ('[stop] {0} PID {1}' -f $process.Role, $process.ProcessId) -ForegroundColor Yellow
        Stop-Process -Id $process.ProcessId -Force -ErrorAction SilentlyContinue
        $stopped[$process.ProcessId] = $true
    }
    return $stopped.Count
}








