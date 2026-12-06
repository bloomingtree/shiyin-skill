@echo off
rem Shiyin skill launcher: find a Python with librosa, then run scripts\shiyin.py
setlocal EnableExtensions
set "SKILL_DIR=%~dp0.."
set "PYEXE="

if not "%SHIYIN_PYTHON%"=="" if exist "%SHIYIN_PYTHON%" set "PYEXE=%SHIYIN_PYTHON%"

if not defined PYEXE if exist "%USERPROFILE%\.shiyin\python.txt" (
  set /p PYEXE=<"%USERPROFILE%\.shiyin\python.txt"
)

if not defined PYEXE (
  where py >nul 2>nul
  if not errorlevel 1 set "PYEXE=py"
)
if not defined PYEXE (
  where python3 >nul 2>nul
  if not errorlevel 1 set "PYEXE=python3"
)
if not defined PYEXE (
  where python >nul 2>nul
  if not errorlevel 1 set "PYEXE=python"
)

if not defined PYEXE (
  echo [error] Python not found. Run install.ps1 or set SHIYIN_PYTHON to a Python 3.10/3.11 with librosa.
  exit /b 4
)

set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"
"%PYEXE%" "%SKILL_DIR%\scripts\shiyin.py" %*
exit /b %errorlevel%
