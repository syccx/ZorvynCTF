@echo off
rem Zorvyn CTF dispatcher persistent runner.
rem Two pitfalls (found 2026-11-19 during the rename migration):
rem 1. zorvyn.exe shim AND "python -m zorvyn.cli" both die silently when
rem    started hidden/detached (exit 0/1, zero output). Calling cli.main()
rem    via python -c is the only reliable entry.
rem 2. Start-Process -RedirectStandardOutput + logging StreamHandler yields
rem    zero bytes; cmd ">>" redirection is the only channel that works.
cd /d "%~dp0"
if not exist ".runtime-logs" mkdir ".runtime-logs"
.venv\Scripts\python.exe -X utf8 -u -c "import sys; sys.path.insert(0, r'%~dp0src'); sys.argv=['zorvyn','dispatch','--server','http://127.0.0.1:8000']; from zorvyn.cli import main; main()" >> .runtime-logs\dispatcher.log 2>> .runtime-logs\dispatcher-error.log
