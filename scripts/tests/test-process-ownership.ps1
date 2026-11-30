$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\project-processes.ps1')

$root = 'D:\CTF项目\ZorvynCTF'
$python = 'C:\Users\30357\AppData\Roaming\uv\python\cpython-3.14-windows-x86_64-none\python.exe'
$venvPython = Join-Path $root 'zorvyn\.venv\Scripts\python.exe'
$src = Join-Path $root 'zorvyn\src'
$dispatcherCode = "-X utf8 -u -c `"import sys; sys.path.insert(0, r'$src'); sys.argv=['zorvyn','dispatch','--server','http://127.0.0.1:8000']; from zorvyn.cli import main; main()`""
$serverLauncher = "`"$venvPython`" -m uvicorn --app-dir `"$src`" zorvyn.server.app:app --host 127.0.0.1 --port 8000"
$dispatcherLauncher = "`"$venvPython`" -X utf8 -u -c `"import sys; sys.path.insert(0, r'$src'); sys.argv=['zorvyn','dispatch','--server','http://127.0.0.1:8000']; from zorvyn.cli import main; main()`""
$processes = @(
    [pscustomobject]@{ ProcessId = 10; ParentProcessId = 1; Name = 'cmd.exe'; ExecutablePath = 'C:\Windows\System32\cmd.exe'; CommandLine = "cmd.exe /c `"$root\zorvyn\dispatcher-run.cmd`"" },
    [pscustomobject]@{ ProcessId = 11; ParentProcessId = 10; Name = 'python.exe'; ExecutablePath = $python; CommandLine = $dispatcherCode },
    [pscustomobject]@{ ProcessId = 12; ParentProcessId = 20; Name = 'python.exe'; ExecutablePath = $python; CommandLine = "-X utf8 -m uvicorn --app-dir `"$src`" zorvyn.server.app:app --host 127.0.0.1 --port 8000" },
    [pscustomobject]@{ ProcessId = 13; ParentProcessId = 1; Name = 'node.exe'; ExecutablePath = 'C:\Program Files\nodejs\node.exe'; CommandLine = "node $root\web\node_modules\next\dist\server\lib\start-server.js" },
    [pscustomobject]@{ ProcessId = 16; ParentProcessId = 1; Name = 'cmd.exe'; ExecutablePath = 'C:\Windows\System32\cmd.exe'; CommandLine = "cmd.exe /c cd /d `"$root\web`" && pnpm dev" },
    [pscustomobject]@{ ProcessId = 14; ParentProcessId = 1; Name = 'python.exe'; ExecutablePath = 'C:\Python312\python.exe'; CommandLine = 'python unrelated_server.py' },
    [pscustomobject]@{ ProcessId = 15; ParentProcessId = 1; Name = 'node.exe'; ExecutablePath = 'C:\Program Files\nodejs\node.exe'; CommandLine = 'node C:\other-project\web\node_modules\next\dist\bin\next dev -p 3000' },
    [pscustomobject]@{ ProcessId = 17; ParentProcessId = 1; Name = 'cmd.exe'; ExecutablePath = 'C:\Windows\System32\cmd.exe'; CommandLine = "cmd.exe /c cd /d `"${root}-other\web`" && pnpm dev" },
    [pscustomobject]@{ ProcessId = 18; ParentProcessId = 1; Name = 'python.exe'; ExecutablePath = $python; CommandLine = '-m uvicorn --app-dir C:\Other\zorvyn\src zorvyn.server.app:app --port 8000' },
    [pscustomobject]@{ ProcessId = 20; ParentProcessId = 1; Name = 'python.exe'; ExecutablePath = $venvPython; CommandLine = $serverLauncher },
    [pscustomobject]@{ ProcessId = 45112; ParentProcessId = 20; Name = 'python.exe'; ExecutablePath = $python; CommandLine = "`"$python`" -m uvicorn --app-dir `"$src`" zorvyn.server.app:app --host 127.0.0.1 --port 8000" },
    [pscustomobject]@{ ProcessId = 22; ParentProcessId = 1; Name = 'python.exe'; ExecutablePath = $venvPython; CommandLine = $dispatcherLauncher },
    [pscustomobject]@{ ProcessId = 23; ParentProcessId = 22; Name = 'python.exe'; ExecutablePath = $python; CommandLine = $dispatcherCode },
    [pscustomobject]@{ ProcessId = 24; ParentProcessId = 25; Name = 'python.exe'; ExecutablePath = $python; CommandLine = "`"$python`" -m uvicorn --app-dir `"$src`" zorvyn.server.app:app --port 8000" },
    [pscustomobject]@{ ProcessId = 25; ParentProcessId = 1; Name = 'python.exe'; ExecutablePath = 'C:\Other\zorvyn\.venv\Scripts\python.exe'; CommandLine = $serverLauncher },
    [pscustomobject]@{ ProcessId = 26; ParentProcessId = 27; Name = 'python.exe'; ExecutablePath = $python; CommandLine = $dispatcherCode },
    [pscustomobject]@{ ProcessId = 27; ParentProcessId = 1; Name = 'python.exe'; ExecutablePath = 'C:\Other\zorvyn\.venv\Scripts\python.exe'; CommandLine = $dispatcherLauncher }
)
$dispatcherRole = Get-ZorvynProcessRole -Root $root -Process $processes[1] -Processes $processes
if ($dispatcherRole -ne 'dispatcher') { throw "Project dispatcher not recognized: $dispatcherRole" }

$serverRole = Get-ZorvynProcessRole -Root $root -Process $processes[2] -Processes $processes
if ($serverRole -ne 'server') { throw "Project server not recognized: $serverRole" }

$webRole = Get-ZorvynProcessRole -Root $root -Process $processes[3] -Processes $processes
if ($webRole -ne 'web') { throw "Project web process not recognized: $webRole" }
$webLauncherRole = Get-ZorvynProcessRole -Root $root -Process $processes[4] -Processes $processes
if ($webLauncherRole -ne 'web') { throw "Project web launcher not recognized: $webLauncherRole" }

$unrelatedRole = Get-ZorvynProcessRole -Root $root -Process $processes[5] -Processes $processes
if ($unrelatedRole) { throw "Unrelated process was classified as $unrelatedRole" }

$unrelatedWebRole = Get-ZorvynProcessRole -Root $root -Process $processes[6] -Processes $processes
if ($unrelatedWebRole) { throw "Unrelated web process was classified as $unrelatedWebRole" }
$siblingWebRole = Get-ZorvynProcessRole -Root $root -Process $processes[7] -Processes $processes
if ($siblingWebRole) { throw "Sibling checkout was classified as $siblingWebRole" }
$foreignZorvynRole = Get-ZorvynProcessRole -Root $root -Process $processes[8] -Processes $processes
if ($foreignZorvynRole) { throw "Foreign Zorvyn source path was classified as $foreignZorvynRole" }
$legacyServerRole = Get-ZorvynProcessRole -Root $root -Process $processes[10] -Processes $processes
if ($legacyServerRole -ne 'server') { throw "uv-managed Server child was not recognized from its checkout launcher parent: $legacyServerRole" }
$legacyDispatcherRole = Get-ZorvynProcessRole -Root $root -Process $processes[12] -Processes $processes
if ($legacyDispatcherRole -ne 'dispatcher') { throw "uv-managed Dispatcher child was not recognized from its checkout launcher parent: $legacyDispatcherRole" }
$foreignParentServerRole = Get-ZorvynProcessRole -Root $root -Process $processes[13] -Processes $processes
if ($foreignParentServerRole) { throw "uv-managed server with foreign launcher parent was classified as $foreignParentServerRole" }
$foreignParentDispatcherRole = Get-ZorvynProcessRole -Root $root -Process $processes[15] -Processes $processes
if ($foreignParentDispatcherRole) { throw "uv-managed dispatcher with foreign launcher parent was classified as $foreignParentDispatcherRole" }

$script:FakeProcesses = @([pscustomobject]@{
    ProcessId = 99; ParentProcessId = 1; Name = 'python.exe'
    ExecutablePath = 'C:\Python312\python.exe'; CommandLine = 'python unrelated_server.py'
})
function Get-CimInstance {
    param([string]$ClassName, [string]$Filter, [string]$ErrorAction)
    return $script:FakeProcesses
}
function Get-NetTCPConnection {
    param([int]$LocalPort, [string]$State, [string]$ErrorAction)
    return [pscustomobject]@{ OwningProcess = 99 }
}
function Stop-Process {
    throw 'Stop-ZorvynStack attempted to kill an unrelated listener.'
}
$stoppedCount = Stop-ZorvynStack -Root $root
if ($stoppedCount -ne 0) { throw "Expected no project process to stop; got $stoppedCount" }

Write-Output 'process ownership tests passed'








