@echo off
setlocal
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start_bridge.ps1" -Restart
if errorlevel 1 (
  echo.
  echo ChatG-PET could not start. Run DIAGNOSTIC.cmd for details.
  pause
  exit /b 1
)
