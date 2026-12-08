@echo off
:: oc_station_metadata_form.bat
:: (The version number is in src\version.py. The .py files are in the src folder.)
::
:: Launcher for the OC Station Metadata Form app.
::
:: ChangeLog
:: 2026.12.03_01: Only the Company Portal Python 3.12 is used (called by
::   its full path, so Miniforge/other Pythons on PATH are ignored); if
::   it is not found, the problem is logged and the user is told to
::   install it from Company Portal. Removed the search of other Python
::   locations and the pip check (pip is never used - libs are vendored).
::   The log moved out of the app folder to
::   %LOCALAPPDATA%\oc_station_metadata_form\logs\ (then %TEMP%). No
::   Home_Drive: this app is used offline at sea. The window now closes by
::   itself after a normal run; it only waits for a key press when
::   something went wrong.
::
:: Note: the app's own output is captured to a temp file and appended to
:: the log after the app exits, so it will not appear in the log while
:: the app is still open.
setlocal enabledelayedexpansion

set "SCRIPT=%~dp0src\oc_station_metadata_form.py"
set "APPNAME=oc_station_metadata_form"
set "PYEXE=%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe"
set "NEEDPAUSE="

:: ---- Find the log folder: LOCALAPPDATA first, then TEMP
set "LOGDIR=%LOCALAPPDATA%\%APPNAME%\logs"
if not exist "%LOGDIR%\" mkdir "%LOGDIR%" >nul 2>&1
if not exist "%LOGDIR%\" set "LOGDIR=%TEMP%"
set "LOGFILE=%LOGDIR%\%APPNAME%.log"

echo === Script started at %DATE% %TIME% === >> "%LOGFILE%"
echo Log file: %LOGFILE% >> "%LOGFILE%"

:: ---- Check for the Company Portal Python 3.12
echo Checking for Python 3.12 (Company Portal)...
echo Checking for Python 3.12 (Company Portal)... >> "%LOGFILE%"

set "VERFILE=%TEMP%\%APPNAME%_pyver.tmp"
set "PYVERSION="
"%PYEXE%" --version > "%VERFILE%" 2>&1
set /p PYVERSION=<"%VERFILE%"
del "%VERFILE%" >nul 2>&1

if not defined PYVERSION goto PythonMissing
if "!PYVERSION:~0,12!"=="Python 3.12." goto RunScript
goto PythonMissing

:PythonMissing
set "NEEDPAUSE=1"
echo.
echo ERROR: Python 3.12 from Company Portal was not found.
echo Expected: %PYEXE%
echo.
echo This app requires the Company Portal version of Python 3.12.
echo Please open Company Portal, install Python 3.12, then start this app again.
echo ERROR: Python 3.12 from Company Portal was not found. >> "%LOGFILE%"
echo Expected: %PYEXE% >> "%LOGFILE%"
if defined PYVERSION (
    echo Found instead: !PYVERSION! >> "%LOGFILE%"
) else (
    echo No version output from that path. >> "%LOGFILE%"
)
goto Done

:RunScript
echo Python version "!PYVERSION!" found at %PYEXE%
echo Python version "!PYVERSION!" found at %PYEXE% >> "%LOGFILE%"
echo Running %SCRIPT%...
echo Running %SCRIPT%... >> "%LOGFILE%"

:: Capture the app's output to a temp file, then append it to the log
set "TMPLOG=%TEMP%\%APPNAME%_output.tmp"
"%PYEXE%" "%SCRIPT%" > "%TMPLOG%" 2>&1
set "EXITCODE=%ERRORLEVEL%"

type "%TMPLOG%" >> "%LOGFILE%"

if %EXITCODE% NEQ 0 (
    set "NEEDPAUSE=1"
    echo Error occurred while running %SCRIPT%.
    echo Error occurred while running %SCRIPT%. >> "%LOGFILE%"
    type "%TMPLOG%"
    echo Exit code: %EXITCODE% >> "%LOGFILE%"
) else (
    echo Script completed successfully.
    echo Script completed successfully. >> "%LOGFILE%"
)

:Done
echo.
echo === Script ended at %DATE% %TIME% === >> "%LOGFILE%"
echo. >> "%LOGFILE%"
if defined NEEDPAUSE pause
endlocal
