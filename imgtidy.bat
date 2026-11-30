@echo off
rem IMGTidy command launcher. Usage: imgtidy <command>   (imgtidy help for the list)
setlocal
set "IMGTIDY_HOME=%~dp0"
if not exist "%IMGTIDY_HOME%.venv\Scripts\python.exe" (
  echo IMGTidy is not installed yet. Run setup.bat first.
  exit /b 1
)
set "PYTHONPATH=%IMGTIDY_HOME%backend"
set "PYTHONUTF8=1"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"
"%IMGTIDY_HOME%.venv\Scripts\python.exe" -m imgtidy %*
exit /b %errorlevel%
