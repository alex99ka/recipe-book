@echo off
rem Double-click with the Note 10 plugged in by USB (USB debugging on).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup-phone.ps1"
echo.
pause
