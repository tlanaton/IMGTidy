@echo off
setlocal
set "SETUP=%~1"
if not defined SETUP set /p "SETUP=Full path to M34.8.1 setup executable: "
set "SETUP=%SETUP:"=%"
if not exist "%SETUP%" (echo Setup not found.& pause & exit /b 1)
start "" /wait "%SETUP%" /DIAGNOSTIC
 echo Setup exit code: %errorlevel%
 echo Logs: %TEMP%\IMGTidy-M34-8-1-*.log
pause
