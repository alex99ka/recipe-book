@echo off
rem Double-click from this PC. Sets up the friend's recipe server on the Pi over SSH.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup-pi.ps1"
echo.
pause
