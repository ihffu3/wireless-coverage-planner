@echo off
chcp 65001 >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\初始化.ps1" %*
set "launcherExit=%errorlevel%"
pause
exit /b %launcherExit%
