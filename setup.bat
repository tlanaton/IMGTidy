@echo off
setlocal
cd /d "%~dp0"
set "LOG=%~dp0setup.log"
echo.
echo  IMGTidy setup - diagnostic mode
echo  A full log will be saved to setup.log in this folder.
echo.
call "%~dp0setup-core.bat" > "%LOG%" 2>&1
set "RESULT=%errorlevel%"
echo.
echo  ---------------- Setup output ----------------
 type "%LOG%"
echo.
if not "%RESULT%"=="0" (
  echo  Setup did not complete. Please send setup.log to ChatGPT.
) else (
  echo  Setup completed. You can now open Start IMGTidy.bat.
)
echo.
pause
exit /b %RESULT%
