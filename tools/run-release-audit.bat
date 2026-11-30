@echo off
setlocal DisableDelayedExpansion
set "TARGET="
set /p "TARGET=Enter the full IMGTidy installation folder (without quotes): "
if not defined TARGET goto :fail
set "PY=%TARGET%\engine\env\Scripts\python.exe"
if not exist "%PY%" set "PY=%TARGET%\.venv\Scripts\python.exe"
if not exist "%PY%" goto :fail
set "OUT=%TEMP%\IMGTidy-release-audit-%RANDOM%-%RANDOM%"
echo Reports may contain local paths and package versions. The online audit sends package names and versions to vulnerability services.
choice /C YN /M "Run online vulnerability audit in a separate temporary environment"
if errorlevel 2 goto :offline
"%PY%" "%~dp0collect-release-audit.py" --target "%TARGET%" --output "%OUT%"
goto :done
:offline
"%PY%" "%~dp0collect-release-audit.py" --target "%TARGET%" --output "%OUT%" --offline
:done
set "RESULT=%ERRORLEVEL%"
echo Reports: %OUT%
echo Exit code: %RESULT% (nonzero means findings or incomplete checks)
pause
exit /b %RESULT%
:fail
echo Could not find the IMGTidy Python interpreter. Check the installation folder.
pause
exit /b 1
