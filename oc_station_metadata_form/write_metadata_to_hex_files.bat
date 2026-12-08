@echo off
rem write_metadata_to_hex_files.bat
rem Starts src\write_metadata_to_hex_files.ps1 (the script is in the src folder next to this file).
rem Two windows open in turn: choose the folder with the .hex files, then the CSV file.
rem (Advanced: any arguments given to this .bat are passed on to the script.)
cd /d "%~dp0"
if not exist "%~dp0src\write_metadata_to_hex_files.ps1" (
    echo ERROR: src\write_metadata_to_hex_files.ps1 was not found next to this .bat file.
    pause
    exit /b 1
)
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0src\write_metadata_to_hex_files.ps1" %*
set "rc=%errorlevel%"
echo.
if "%rc%"=="0" echo Finished. The updated copies are in the hex_files_with_metadata folder inside the .hex folder you chose.
if "%rc%"=="-1" echo Finished with a problem: nothing was changed or not everything was done. Read the messages above.
if "%rc%"=="-2" echo Finished, but some .hex files could not be written. Read the messages above.
if "%rc%"=="-4" echo Cancelled. Nothing was done.
echo The log file is %LOCALAPPDATA%\write_metadata_to_hex_files\write_metadata_to_hex_files.log
echo.
pause
exit /b %rc%
