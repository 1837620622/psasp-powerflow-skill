@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PY=%LOCALAPPDATA%\PSASP-Powerflow\venv\Scripts\python.exe"
set "MODE=--update"
if /i "%~1"=="--check" set "MODE=--check-update"
if /i "%~1"=="--check-update" set "MODE=--check-update"
if not "%~2"=="" (
  echo Usage: 04-update.cmd [--update ^| --check ^| --check-update]
  exit /b 2
)
if not "%~1"=="" if /i not "%~1"=="--update" if "%MODE%"=="--update" (
  echo Usage: 04-update.cmd [--update ^| --check ^| --check-update]
  exit /b 2
)
if not exist "%PY%" (
  echo Run 01-install.cmd first.
  exit /b 3
)
"%PY%" -I -B -X utf8 "%~dp0tools\auto_install.py" %MODE%
set "STATUS=%ERRORLEVEL%"
if not "%PSASP_NONINTERACTIVE%"=="1" pause
exit /b %STATUS%
