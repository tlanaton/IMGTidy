@echo off
setlocal
python "%~dp0prepare-public-release.py"
if errorlevel 1 echo Staging failed. See the message above. Do not publish these assets.
pause
