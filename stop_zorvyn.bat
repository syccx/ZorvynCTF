@echo off
chcp 65001 >nul
setlocal
echo ============================================
echo   Zorvyn CTF Workbench - Graceful Stop
echo ============================================

powershell -NoProfile -Command ^
  "$ports = @(3000, 8000); " ^
  "$pids = Get-NetTCPConnection -LocalPort $ports -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique; " ^
  "if ($pids) { Stop-Process -Id $pids -Force -ErrorAction SilentlyContinue; Write-Host ('[OK] Stopped web/server PIDs: ' + ($pids -join ', ')) } else { Write-Host '[INFO] Ports 3000/8000 not listening.' }; " ^
  "$disp = Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -match 'zorvyn\.cli.*dispatch' } | Select-Object -ExpandProperty ProcessId; " ^
  "if ($disp) { Stop-Process -Id $disp -Force -ErrorAction SilentlyContinue; Write-Host ('[OK] Stopped dispatcher PIDs: ' + ($disp -join ', ')) } else { Write-Host '[INFO] No dispatcher process found.' }"

echo [DONE] All Zorvyn services stopped.
pause
endlocal
exit /b 0
