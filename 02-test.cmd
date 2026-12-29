@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "PSASP_PY=%LOCALAPPDATA%\PSASP-Powerflow\venv\Scripts\python.exe"
if not exist "%PSASP_PY%" (
  echo Run 01-install.cmd first.
  set "STATUS=3"
  goto finish
)
if not exist "%~dp0skills\psasp-powerflow\scripts\windows_test.py" (
  echo Extract the entire release ZIP first.
  set "STATUS=3"
  goto finish
)
"%PSASP_PY%" -E -s -B -X utf8 "%~dp0skills\psasp-powerflow\scripts\windows_test.py" %*
set "STATUS=%ERRORLEVEL%"
:finish
if not "%PSASP_NONINTERACTIVE%"=="1" pause
exit /b %STATUS%
