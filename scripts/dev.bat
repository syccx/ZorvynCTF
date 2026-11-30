@echo off
rem Zorvyn CTF 操作台本机开发一键启动（Windows）
rem 用法：
rem   scripts\dev.bat                    启动 server + web
rem   scripts\dev.bat --with-dispatcher  同时启动 dispatcher（配置来自 UI 算力页）
chcp 65001 >nul
setlocal

rem uv 若不在系统 PATH，自动补上常见安装位置
where uv >nul 2>&1
if errorlevel 1 (
  set "PATH=%PATH%;%USERPROFILE%\.local\bin;%LOCALAPPDATA%\Programs\uv;%APPDATA%\Python\Python313\Scripts;%APPDATA%\Python\Python312\Scripts;%APPDATA%\Python\Python311\Scripts"
)

set "ROOT_DIR=%~dp0.."

echo [ZorvynCTF] 启动 zorvyn-server (http://127.0.0.1:8000)
start "zorvyn-server" cmd /k "cd /d ""%ROOT_DIR%\zorvyn"" && uv run zorvyn serve --host 127.0.0.1"

echo [ZorvynCTF] 启动 zorvyn-web (http://localhost:3000)
start "zorvyn-web" cmd /k "cd /d ""%ROOT_DIR%\web"" && pnpm dev"

if /i "%~1"=="--with-dispatcher" (
  echo [ZorvynCTF] 等待 server 就绪后启动 zorvyn-dispatcher
  timeout /t 3 /nobreak >nul
  start "zorvyn-dispatcher" cmd /k "cd /d ""%ROOT_DIR%\zorvyn"" && uv run zorvyn dispatch --server http://127.0.0.1:8000"
)

echo.
echo [ZorvynCTF] 已在独立窗口启动，浏览器打开 http://localhost:3000
echo [ZorvynCTF] 关闭对应窗口即可停止各服务
timeout /t 3 >nul
endlocal
