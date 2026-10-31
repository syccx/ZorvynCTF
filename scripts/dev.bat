@echo off
rem CairnCTF 本机开发一键启动（Windows）
rem 用法：
rem   scripts\dev.bat                    启动 server + web
rem   scripts\dev.bat --with-dispatcher  同时启动 dispatcher（配置来自 UI 算力页）
chcp 65001 >nul
setlocal

rem uv 若不在系统 PATH，自动补上常见安装位置
where uv >nul 2>&1
if errorlevel 1 (
  set "PATH=%PATH%;%APPDATA%\Python\Python311\Scripts;%LOCALAPPDATA%\Programs\uv"
)

echo [CairnCTF] 启动 cairn-server (http://127.0.0.1:8000)
start "cairn-server" cmd /k "cd /d %~dp0..\cairn && uv run cairn serve --host 127.0.0.1"

echo [CairnCTF] 启动 cairn-web (http://localhost:3000)
start "cairn-web" cmd /k "cd /d %~dp0..\web && pnpm dev"

if /i "%~1"=="--with-dispatcher" (
  echo [CairnCTF] 启动 cairn-dispatcher
  start "cairn-dispatcher" cmd /k "cd /d %~dp0..\cairn && uv run cairn dispatch --server http://127.0.0.1:8000"
)

echo.
echo [CairnCTF] 已在独立窗口启动，浏览器打开 http://localhost:3000
echo [CairnCTF] 关闭对应窗口即可停止各服务
timeout /t 3 >nul
endlocal
