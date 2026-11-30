# Import Des-CTF-Knowledge technique cards into Zorvyn CTF technique_cards.
# Usage:  .\scripts\import-kb-cards.ps1 [-KbRoot "path"] [-DbPath "path"] [-DryRun]
#
# ASCII-only on purpose: Windows PowerShell 5.1 reads BOM-less .ps1 as ANSI/GBK,
# and the default KB path contains non-ASCII characters. The default lives in
# zorvyn/server/kb_import_cli.py (DEFAULT_KB_ROOT) which is read as UTF-8 - safe.
# Pass -KbRoot only to override; it may contain non-ASCII when supplied at runtime.

param(
    [string]$KbRoot = "",
    [string]$DbPath = "",
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

$zorvynRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $zorvynRoot "zorvyn\.venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Error "python not found: $python (run zorvyn\.venv setup first)"
    exit 1
}

$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

# CLI (-m zorvyn.server.kb_import_cli) reads these; keep names in sync there.
# Every switch also CLEARS its variable when absent - each invocation must be
# self-contained (a prior -DryRun in the same shell would otherwise leak).
if ($KbRoot) { $env:ZORVYN_KB_ROOT = $KbRoot } else { Remove-Item Env:ZORVYN_KB_ROOT -ErrorAction SilentlyContinue }
if ($DbPath) { $env:ZORVYN_DB = $DbPath } else { Remove-Item Env:ZORVYN_DB -ErrorAction SilentlyContinue }
if ($DryRun) { $env:KB_IMPORT_DRY_RUN = "1" } else { Remove-Item Env:KB_IMPORT_DRY_RUN -ErrorAction SilentlyContinue }

& $python -m zorvyn.server.kb_import_cli
exit $LASTEXITCODE
