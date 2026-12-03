@echo off
:: oc_m_data_quality_entry.bat
:: Version: 2026.12.02_01
::
:: Launcher for the OC_M data-quality entry app.
::
:: ChangeLog
:: 2026.12.02_01: Only the Company Portal Python 3.12 is used (called by
::   its full path, so Miniforge/other Pythons on PATH are ignored); if
::   it is not found, the problem is logged and the user is told to
::   install it from Company Portal. Removed the search of other Python
::   locations and the pip check (pip is never used - libs are vendored).
::   The log moved out of the app folder to
::   Home_Drive\app_data\oc_m_data_quality_entry\logs\, falling back to
::   %LOCALAPPDATA%\oc_m_data_quality_entry\logs\ (then %TEMP%).
::
:: Note: the app's own output is captured to a temp file and appended to
:: the log after the app exits, so it will not appear in the log while
:: the app is still open.
setlocal enabledelayedexpansion

set "SCRIPT=%~dp0main.py"
set "APPNAME=oc_m_data_quality_entry"
set "PYEXE=%LOCALAPPDATA%\Microsoft\WindowsApps\python.exe"

:: ---- Find the log folder: Home_Drive first, then LOCALAPPDATA, then TEMP
set "HD_DIR="
if defined OneDriveCommercial if exist "%OneDriveCommercial%\Home_Drive\" set "HD_DIR=%OneDriveCommercial%\Home_Drive"
if not defined HD_DIR if exist "%USERPROFILE%\OneDrive - DOI\Home_Drive\" set "HD_DIR=%USERPROFILE%\OneDrive - DOI\Home_Drive"

set "LOGDIR=%LOCALAPPDATA%\%APPNAME%\logs"
if defined HD_DIR set "LOGDIR=%HD_DIR%\app_data\%APPNAME%\logs"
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
goto End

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
    echo Error occurred while running %SCRIPT%.
    echo Error occurred while running %SCRIPT%. >> "%LOGFILE%"
    type "%TMPLOG%"
    echo Exit code: %EXITCODE% >> "%LOGFILE%"
) else (
    echo Script completed successfully.
    echo Script completed successfully. >> "%LOGFILE%"
)

:End
echo.
echo === Script ended at %DATE% %TIME% === >> "%LOGFILE%"
echo. >> "%LOGFILE%"
pause
endlocal
