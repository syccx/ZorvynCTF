@echo off
chcp 65001 >nul
setlocal
echo ============================================
echo   Zorvyn CTF Workbench - One-Click Launcher
echo ============================================

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

echo [1/4] Checking Docker Desktop...
docker version --format "{{.Server.Version}}" >nul 2>&1
if errorlevel 1 (
  if exist "C:\Program Files\Docker\Docker\Docker Desktop.exe" (
    echo Starting Docker Desktop...
    start "Docker Desktop" "C:\Program Files\Docker\Docker\Docker Desktop.exe"
  )
  :wait_docker
  timeout /t 3 /nobreak >nul
  docker version --format "{{.Server.Version}}" >nul 2>&1
  if errorlevel 1 goto wait_docker
)
echo [OK] Docker is ready.

echo [2/4] Starting Zorvyn Backend (port 8000)...
netstat -ano | findstr ":8000" | findstr "LISTENING" >nul
if errorlevel 1 (
  start "Zorvyn Server" /D "%ROOT%\zorvyn" cmd /k ".venv\Scripts\python.exe -X utf8 -m uvicorn zorvyn.server.app:app --app-dir %ROOT%\zorvyn\src --host 127.0.0.1 --port 8000"
  timeout /t 3 /nobreak >nul
) else (
  echo [OK] Backend already listening on port 8000.
)

echo [3/4] Starting Zorvyn Dispatcher...
wmic process where "name='python.exe' and commandline like '%%zorvyn.cli%%dispatch%%'" get ProcessId 2>nul | findstr /R "[0-9]" >nul
if errorlevel 1 (
  start "Zorvyn Dispatcher" /D "%ROOT%\zorvyn" cmd /k ".venv\Scripts\python.exe -X utf8 -m zorvyn.cli dispatch --server http://127.0.0.1:8000"
) else (
  echo [OK] Dispatcher already running.
)

echo [4/4] Starting Zorvyn Web Frontend (port 3000)...
netstat -ano | findstr ":3000" | findstr "LISTENING" >nul
if errorlevel 1 (
  start "Zorvyn Web" /D "%ROOT%\web" cmd /k "npm run start -- -p 3000"
  timeout /t 4 /nobreak >nul
) else (
  echo [OK] Web already listening on port 3000.
)

start "" http://localhost:3000
echo.
echo [DONE] Zorvyn CTF Workbench is running at http://localhost:3000
endlocal
exit /b 0
