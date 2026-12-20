@echo off
setlocal
cd /d "%~dp0"
set "PYEXE=%~dp0.venv\Scripts\python.exe"
if not exist "%PYEXE%" set "PYEXE=python"
"%PYEXE%" -u "%~dp0visor_eeg.py"
if errorlevel 1 (
  echo.
  echo No se pudo abrir el visor. Revisa el mensaje o lee README.md.
  pause
)
