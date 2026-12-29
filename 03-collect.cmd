@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "PSASP_PY=%LOCALAPPDATA%\PSASP-Powerflow\venv\Scripts\python.exe"
set "PSASP_COLLECT=%~dp0skills\psasp-powerflow\scripts\collect_drawings.py"
if not exist "%PSASP_PY%" (
  echo Run 01-install.cmd first.
  set "STATUS=3"
  goto finish
)
if not exist "%PSASP_COLLECT%" (
  echo Extract the entire release ZIP first.
  set "STATUS=3"
  goto finish
)
"%PSASP_PY%" -E -s -B -u -X utf8 "%PSASP_COLLECT%" %*
set "STATUS=%ERRORLEVEL%"
:finish
if "%~1"=="" if not "%PSASP_NONINTERACTIVE%"=="1" pause
exit /b %STATUS%
