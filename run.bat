@echo off
setlocal
set "script_dir=%~dp0"
set "script_dir=%script_dir:\=/%"
if not defined COMMS_BRIDGE_HOME set "COMMS_BRIDGE_HOME=%LOCALAPPDATA%\Comms Bridge"
set "uv_exe=%COMMS_BRIDGE_HOME%\bin\uv.exe"
if not exist "%uv_exe%" (
    where uv.exe >nul 2>nul
    if errorlevel 1 (
        echo Run scripts\install.bat first. 1>&2
        exit /b 1
    )
    set "uv_exe=uv.exe"
)

if exist "%~dp0.env" (
    "%uv_exe%" run --locked --quiet --env-file "%script_dir%.env" --script "%script_dir%src/system.py" %*
) else (
    "%uv_exe%" run --locked --no-env-file --script "%script_dir%src/system.py" %*
)
exit /b %errorlevel%
