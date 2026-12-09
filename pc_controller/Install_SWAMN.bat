@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install_SWAMN.ps1"
if errorlevel 1 (
    echo.
    echo Installation failed. Press any key to exit...
    pause >nul
)
