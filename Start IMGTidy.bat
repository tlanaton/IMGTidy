@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo IMGTidy's private Python environment is missing.
  echo Run setup.bat and check setup.log for the first error.
  pause
  exit /b 1
)
if not exist "app\node_modules\electron\dist\electron.exe" (
  echo IMGTidy's desktop window is not installed.
  echo Run setup.bat and check setup.log for the first error.
  pause
  exit /b 1
)
start "" "app\node_modules\electron\dist\electron.exe" "%~dp0app"
