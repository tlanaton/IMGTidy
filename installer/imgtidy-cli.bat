@echo off
rem IMGTidy command line (advanced). Usage: imgtidy-cli help
setlocal
set "ENGINE=%~dp0"
set "PYTHONPATH=%ENGINE%backend"
set "PYTHONUTF8=1"
set "HF_HOME=%ENGINE%..\models"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"
set "PATH=%ENGINE%ffmpeg\bin;%PATH%"
set "IMGTIDY_SITE_PACKAGES=%ENGINE%env\Lib\site-packages"
rem Use the real Python (keeps working if the IMGTidy folder is moved); skip junction links.
set "BASEPY="
for /f "delims=" %%D in ('dir /b /ad-l "%ENGINE%python\cpython-3*" 2^>nul') do (
  if exist "%ENGINE%python\%%D\python.exe" set "BASEPY=%ENGINE%python\%%D\python.exe"
)
if defined BASEPY (
  "%BASEPY%" -m imgtidy._boot imgtidy %*
) else (
  "%ENGINE%env\Scripts\python.exe" -m imgtidy %*
)
exit /b %errorlevel%
