@echo off
rem Builds IMGTidy.exe (the launcher) in the IMGTidy folder.
setlocal
cd /d "%~dp0.."
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%CSC%" (
  echo [!] The Windows C# compiler was not found, so IMGTidy.exe was not built.
  echo     Use "Start IMGTidy.bat" instead. Everything else works the same.
  exit /b 1
)
if exist "IMGTidy.exe" del /f /q "IMGTidy.exe" >nul 2>nul
"%CSC%" /nologo /target:winexe /optimize+ /platform:anycpu ^
  /reference:System.Windows.Forms.dll ^
  /win32icon:"app\assets\icon.ico" ^
  /out:"IMGTidy.exe" "tools\launcher\IMGTidy.cs"
if errorlevel 1 (
  echo [!] Building IMGTidy.exe failed. Use "Start IMGTidy.bat" instead.
  exit /b 1
)
echo     Built IMGTidy.exe
exit /b 0
