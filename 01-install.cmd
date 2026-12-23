@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "PSASP_PS_MODE="
if "%PSASP_NONINTERACTIVE%"=="1" set "PSASP_PS_MODE=-NonInteractive"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile %PSASP_PS_MODE% -ExecutionPolicy Bypass -File "%~dp0tools\bootstrap.ps1"
set "PSASP_STATUS=%ERRORLEVEL%"
if not "%PSASP_NONINTERACTIVE%"=="1" pause
exit /b %PSASP_STATUS%
