@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo Creating the Codex Muse Python environment...
  where py.exe >nul 2>nul
  if not errorlevel 1 (
    py -3 -m venv .venv || goto :error
  ) else (
    where python.exe >nul 2>nul || (
      echo Python 3 was not found. Run INSTALL_WINDOWS.cmd from the repository root.
      goto :error
    )
    python -m venv .venv || goto :error
  )
)

".venv\Scripts\python.exe" -c "import PIL; import winrt.windows.foundation; import winrt.windows.foundation.collections; import winrt.windows.media.control" >nul 2>nul
if errorlevel 1 (
  echo Installing the bridge dependencies...
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :error
)

".venv\Scripts\python.exe" codex_muse.py %*
if errorlevel 1 goto :error
exit /b 0

:error
echo.
echo Codex Muse could not start. Read the error above.
pause
exit /b 1
