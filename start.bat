@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

set "PS=pwsh"
where pwsh >nul 2>&1 || set "PS=powershell"

set "ARG=%~1"
if /i "%ARG%"=="stop" goto stop
if /i "%ARG%"=="restart" set "RESTART=-Restart"
if /i "%ARG%"=="install" set "INSTALL=-InstallDependencies"

echo ============================================================
echo  智能病历 end-api - Debug 启动
echo  API    http://127.0.0.1:8000   (uvicorn --reload, debug 日志)
echo  Web    http://127.0.0.1:5173   (vite dev)
echo  RAG    http://127.0.0.1:8077   (检索服务，依赖可用时启动)
echo.
echo  账号 doctor / demo-change-me
echo  日志   work\*.log
echo.
echo  用法：start.bat            启动
echo        start.bat restart    先停止旧服务再启动
echo        start.bat install    同时安装依赖
echo        start.bat stop       停止服务
echo ============================================================
echo.

"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start-dev.ps1" -Debug %RESTART% %INSTALL%
set "CODE=%ERRORLEVEL%"
echo.
if not "%CODE%"=="0" (
  echo [失败] 启动失败，退出码 %CODE%。请查看 work\api.stderr.log 等日志。
) else (
  echo [完成] Debug 模式已启动。修改 backend\app 下的代码会自动重载。
  echo        停止服务运行：start.bat stop
)
echo.
pause
exit /b %CODE%

:stop
echo 正在停止本项目开发服务...
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\stop-dev.ps1" -Recover
echo.
pause
exit /b %ERRORLEVEL%
