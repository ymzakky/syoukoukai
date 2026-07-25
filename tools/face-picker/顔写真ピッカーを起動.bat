@echo off
rem ============================================================
rem  Face Picker launcher
rem
rem  Double-click this file to start the application.
rem
rem  Why a .bat instead of a .exe:
rem    Windows 11 "Smart App Control" blocks unsigned self-built
rem    .exe files. python.exe is signed by the Python Software
rem    Foundation, so launching through it works with SAC ON.
rem    (SAC cannot be re-enabled once turned off, so we avoid
rem     asking users to disable it.)
rem
rem  NOTE: keep this file ASCII-only.
rem    cmd.exe reads .bat as the system code page (CP932 on
rem    Japanese Windows). Non-ASCII comments here get mangled
rem    into commands if the file is ever saved as UTF-8, which
rem    breaks startup. Japanese messages below are printed at
rem    runtime after switching the console code page instead.
rem ============================================================

pushd "%~dp0"

rem Prefer pythonw.exe so no console window appears.
set "PY=%~dp0.venv\Scripts\pythonw.exe"
if not exist "%PY%" set "PY=%~dp0.venv\Scripts\python.exe"

if not exist "%PY%" goto :nopython

start "" "%PY%" "%~dp0main.py"
popd
exit /b 0

:nopython
rem Japanese guidance lives in a separate UTF-8 file so this .bat
rem can stay ASCII-only (see the note at the top).
echo.
echo  [ERROR] Python runtime not found.
echo.
echo   Looked in: %~dp0.venv\Scripts\
echo.
if exist "%~dp0scripts\_launch_error.txt" (
  powershell -NoProfile -Command "Get-Content -LiteralPath '%~dp0scripts\_launch_error.txt' -Encoding UTF8 | Write-Host" 2>nul
)
echo.
pause
popd
exit /b 1
