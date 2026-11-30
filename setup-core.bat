@echo off
setlocal
cd /d "%~dp0"
rem Match the standalone installer CUDA 13.2 wheel versions (Windows x64, Python 3.12).
set "TORCH_INDEX=https://download-r2.pytorch.org/whl/cu132"

echo.
echo  ==================================================
echo    IMGTidy setup
echo    This takes 10-30 minutes the first time.
echo    You can run it again any time to repair or update.
echo  ==================================================
echo.

rem ---------------------------------------------------------------- checks
rem Select Python 3.12 explicitly; do not use the system default (which may be 3.15).
where py >nul 2>nul
if errorlevel 1 (
  echo [X] The Windows Python launcher py.exe was not found.
  echo     Install Python 3.12 64-bit from python.org and include the Python Launcher.
  goto :fail
)
py -3.12 -c "import sys; sys.exit(0 if sys.version_info[:2] == (3,12) else 1)"
if errorlevel 1 (
  echo [X] Python 3.12 64-bit is required for this setup.
  echo     Your Python 3.15.1 installation can stay installed.
  echo     Install Python 3.12 alongside it from https://www.python.org/downloads/release/python-31210/
  echo     Include the Python Launcher, then run setup.bat again.
  goto :fail
)
py -3.12 -c "import struct, sys; sys.exit(0 if struct.calcsize('P') == 8 else 1)"
if errorlevel 1 (
  echo [X] Python 3.12 must be the 64-bit version.
  goto :fail
)
where npm >nul 2>nul
if errorlevel 1 (
  echo [X] Node.js was not found.
  echo     Install the LTS version from nodejs.org, then run setup again.
  goto :fail
)
node -e "const [a,b]=process.versions.node.split('.').map(Number); process.exit(a>22 || (a===22 && b>=12) ? 0 : 1)"
if errorlevel 1 (
  echo [X] Node.js 22.12.0 or newer is required. Use a supported LTS release.
  goto :fail
)
rem FFmpeg is optional: the current IMGTidy image workflow does not need it.

rem ---------------------------------------------------------------- python side
if not exist ".venv\Scripts\python.exe" (
  echo [1/6] Creating a private Python environment ...
  py -3.12 -m venv .venv
  if errorlevel 1 goto :fail
) else (
  echo [1/6] Using the existing Python environment
)
set "PY=%~dp0.venv\Scripts\python.exe"

echo [2/6] Updating pip ...
"%PY%" -m pip install --upgrade pip --quiet
if errorlevel 1 goto :fail

echo [3/6] Installing PyTorch with NVIDIA GPU support - about 3 GB ...
"%PY%" -m pip install "%TORCH_INDEX%/torch-2.15.0%%2Bcu132-cp312-cp312-win_amd64.whl" "%TORCH_INDEX%/torchvision-0.29.2%%2Bcu132-py3-none-win_amd64.whl" -r requirements.txt --index-url https://pypi.org/simple
if errorlevel 1 goto :fail

echo [4/6] Installing the other Python libraries ...
set "PYTHONPATH=%~dp0backend"
"%PY%" -m imgtidy.bootstrap torch-constraints ".venv\torch-constraints.txt"
if errorlevel 1 goto :fail
"%PY%" -m pip install -r requirements.txt -c ".venv\torch-constraints.txt"
if errorlevel 1 goto :fail
"%PY%" -m imgtidy.bootstrap torch-constraints ".venv\torch-constraints.txt" --verify
if errorlevel 1 goto :fail
del ".venv\torch-constraints.txt"
set "PYTHONPATH="
if errorlevel 1 goto :fail

rem ---------------------------------------------------------------- app side
echo [5/6] Installing the app window - about 250 MB ...
pushd app
call npm ci --no-audit --no-fund
set "NPMERR=%errorlevel%"
popd
if not "%NPMERR%"=="0" goto :fail
if not exist "app\node_modules\electron\dist\electron.exe" (
  echo [X] The app window was not installed completely. Run setup again.
  goto :fail
)

echo [6/6] Creating IMGTidy.exe and the Desktop shortcut ...
call "%~dp0tools\build-launcher.bat"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\make-shortcut.ps1" -Root "%~dp0."

rem ---------------------------------------------------------------- report
echo.
echo Checking your GPU ...
"%PY%" -c "import torch; ok=torch.cuda.is_available(); print('  PyTorch', torch.__version__, '| GPU:', torch.cuda.get_device_name(0) if ok else 'NOT DETECTED'); import sys; sys.exit(0 if ok else 1)"
if errorlevel 1 (
  echo.
  echo [X] PyTorch cannot see your GPU. Use the standalone installer to repair the engine.
  goto :fail
)
echo.
call "%~dp0imgtidy.bat" doctor
echo.
echo  ==================================================
echo    Done! Open IMGTidy from the shortcut on your
echo    Desktop, or IMGTidy.exe in this folder.
echo  ==================================================
exit /b 0

:fail
echo.
echo Setup did not finish. Scroll up to the first [X] or error message,
echo or copy this whole window's text into the chat.
exit /b 1
