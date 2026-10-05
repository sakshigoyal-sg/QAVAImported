@echo off
REM Double-click launcher for windows_setup.ps1 -- avoids PowerShell's
REM default "scripts are disabled" execution policy without changing any
REM system-wide setting (the bypass is scoped to this one invocation).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows_setup.ps1"
echo.
pause
