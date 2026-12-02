; IMGTidy installer (NSIS 3). Build with installer/build.sh or installer/build.bat.
; Installs per user (no administrator rights) and downloads the heavy parts
; (app window, Python, PyTorch, AI models) during installation.

; Standard NSIS Unicode installer stub; the application runtime remains x64.
Unicode true
ManifestDPIAware true
ManifestSupportedOS Win10
SetCompressor /SOLID lzma
RequestExecutionLevel user

!ifndef VERSION
  !define VERSION "0.5.5"
!endif
!define APPNAME "IMGTidy"
!define PUBLISHER "IMGTidy"
!ifndef REPO_URL
  !define REPO_URL "https://github.com/NovaPMV/IMGTidy"
!endif
!define UNINSTKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\IMGTidy"
!define UNINSTEXE "Uninstall IMGTidy.exe"

!ifdef WINDOWS_SOURCE_PATHS
  !define SRCSEP "\"
!else
  !define SRCSEP "/"
!endif
!ifndef SOURCE_ROOT
  !define SOURCE_ROOT "${__FILEDIR__}/.."
!endif

Name "${APPNAME}"
Caption "${APPNAME} ${VERSION} Setup (M34.8.1)"
UninstallCaption "Uninstall ${APPNAME} (M34.7)"
OutFile "${SOURCE_ROOT}${SRCSEP}dist${SRCSEP}IMGTidy-Setup-${VERSION}.exe"
InstallDir "$LOCALAPPDATA\Programs\IMGTidy"
InstallDirRegKey HKCU "Software\IMGTidy" "InstallDir"
ShowInstDetails show
ShowUninstDetails show
BrandingText "${APPNAME} ${VERSION}"

VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${APPNAME}"
VIAddVersionKey "FileDescription" "${APPNAME} Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "ProductVersion" "${VERSION}"
VIAddVersionKey "CompanyName" "${PUBLISHER}"
VIAddVersionKey "LegalCopyright" "MIT License"

!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "Sections.nsh"
!include "FileFunc.nsh"
!include "x64.nsh"
!include "WinVer.nsh"

Var PS
Var StepNo
Var StepTotal
Var EngineChoice
Var InstallOK
Var RecordInventory
Var ModelRemovalArg
Var SetupMutex
Var SetupLog
Var DiagnosticMode

; ------------------------------------------------------------------ look
!define MUI_ICON "${SOURCE_ROOT}${SRCSEP}app${SRCSEP}assets${SRCSEP}icon.ico"
!define MUI_UNICON "${SOURCE_ROOT}${SRCSEP}app${SRCSEP}assets${SRCSEP}icon.ico"
; Use NSIS built-in wizard artwork to avoid external bitmap dependencies.
!define MUI_ABORTWARNING
!define MUI_CUSTOMFUNCTION_ABORT InstallAbortLog
!define MUI_ABORTWARNING_TEXT "Stop installing IMGTidy? You can run the installer again later; finished steps are skipped."
!define MUI_COMPONENTSPAGE_SMALLDESC

; ------------------------------------------------------------------ pages
!define MUI_WELCOMEPAGE_TITLE "Welcome to IMGTidy ${VERSION}"
!define MUI_WELCOMEPAGE_TITLE_3LINES
!define MUI_WELCOMEPAGE_TEXT "IMGTidy helps video editors find matching images in large collections: cached previews, local AI search by description, picture or colour, and drag-and-drop into Premiere Pro.$\r$\n$\r$\nDisk space: IMGTidy takes up about 13 GB with NVIDIA GPU support, or about 9 GB with the CPU-only version (you choose on a later page). Setup also needs about 4 GB of temporary space while it works.$\r$\n$\r$\nSetup downloads everything IMGTidy needs, so keep this PC online. It takes about 15-45 minutes depending on your connection. Program files use your chosen folder; settings are stored in AppData. No administrator rights are needed.$\r$\n$\r$\nClick Next to continue."
!define MUI_PAGE_CUSTOMFUNCTION_SHOW InstallWelcomeShown
!insertmacro MUI_PAGE_WELCOME

!define MUI_LICENSEPAGE_TEXT_TOP "IMGTidy is free software. Please read the license below."
!insertmacro MUI_PAGE_LICENSE "${SOURCE_ROOT}${SRCSEP}LICENSE"

!define MUI_COMPONENTSPAGE_TEXT_TOP "Choose what to install. Hover over an item to see what it is. The space needed updates as you choose."
!define MUI_COMPONENTSPAGE_TEXT_COMPLIST "Select what to install:"
!insertmacro MUI_PAGE_COMPONENTS

!define MUI_DIRECTORYPAGE_TEXT_TOP "IMGTidy will be installed in the folder below. Image library data defaults to a folder beside IMGTidy and can be relocated in Settings."
!insertmacro MUI_PAGE_DIRECTORY

!define MUI_INSTFILESPAGE_FINISHHEADER_TEXT "Installation complete"
!define MUI_INSTFILESPAGE_FINISHHEADER_SUBTEXT "IMGTidy is ready to use."
!insertmacro MUI_PAGE_INSTFILES

!define MUI_FINISHPAGE_TITLE "IMGTidy is installed"
!define MUI_FINISHPAGE_TEXT "IMGTidy has been installed on your computer.$\r$\n$\r$\nWhen it opens for the first time, it asks where to keep its library (previews and search data) and which image folders to add.$\r$\n$\r$\nClick Finish to close Setup."
!define MUI_FINISHPAGE_RUN "$INSTDIR\IMGTidy.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Launch IMGTidy now"
!define MUI_PAGE_CUSTOMFUNCTION_SHOW FinishShow
!insertmacro MUI_PAGE_FINISH

!define MUI_PAGE_CUSTOMFUNCTION_SHOW un.ConfirmShown
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "English"

; ------------------------------------------------------------------ helpers
!macro FindPowerShell
  ${If} ${FileExists} "$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
    StrCpy $PS "$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
  ${Else}
    StrCpy $PS "$SYSDIR\WindowsPowerShell\v1.0\powershell.exe"
  ${EndIf}
!macroend

!macro CheckAppClosed UN
Function ${UN}CheckAppClosed
  retry:
    nsExec::ExecToStack `"$SYSDIR\cmd.exe" /c tasklist /FI "IMAGENAME eq IMGTidy.exe" /NH | "$SYSDIR\find.exe" /I "IMGTidy.exe"`
    Pop $0
    Pop $1
    ${If} $0 == 0
      MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "IMGTidy is open. Please close it, then click Retry." /SD IDCANCEL IDRETRY retry
      Abort
    ${EndIf}
FunctionEnd
!macroend
!insertmacro CheckAppClosed ""
!insertmacro CheckAppClosed "un."

 ; Append session events outside the installation so a failed uninstall can be diagnosed.
!macro SessionLog EVENT
  Push $0
  Push $1
  Push $2
  System::Call 'kernel32::GetCurrentProcessId() i .r0'
  ClearErrors
  FileOpen $1 "$TEMP\IMGTidy-setup-session-M34-7.log" a
  ${IfNot} ${Errors}
    FileSeek $1 0 END
    FileWrite $1 "M34.7 | ${EVENT} | PID=$0 | EXE=$EXEPATH | ROOT=$INSTDIR$\r$\n"
    FileClose $1
  ${EndIf}
  ClearErrors
  Pop $2
  Pop $1
  Pop $0
!macroend

 ; Separate installer log for each process, outside the install directory.
!macro InstallLog EVENT
  Push $0
  Push $1
  Push $2
  Push $3
  Push $4
  Push $5
  Push $6
  Push $7
  Push $8
  StrCpy $8 "${EVENT}"
  ${GetTime} "" "L" $0 $1 $2 $3 $4 $5 $6
  ClearErrors
  FileOpen $7 "$SetupLog" a
  ${IfNot} ${Errors}
    FileSeek $7 0 END
    FileWrite $7 "$2-$1-$0 $4:$5:$6 | M34.8.1 | $8 | ROOT=$INSTDIR$\r$\n"
    FileClose $7
  ${EndIf}
  ClearErrors
  Pop $8
  Pop $7
  Pop $6
  Pop $5
  Pop $4
  Pop $3
  Pop $2
  Pop $1
  Pop $0
!macroend

; Runs one installer step and stops with a clear message if it fails.
!macro RunStep TITLE STEP EXTRA
  IntOp $StepNo $StepNo + 1
  DetailPrint " "
  DetailPrint "---- Step $StepNo of $StepTotal: ${TITLE} ----"
  SetOutPath "$WINDIR"
  !insertmacro InstallLog "step ${STEP} begin"
  nsExec::ExecToLog `"$PS" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$INSTDIR\engine\bootstrap.ps1" -DiagnosticLog "$SetupLog.steps.log" -Step ${STEP} -Root "$INSTDIR" -AppVersion ${VERSION} ${EXTRA}`
  Pop $0
  !insertmacro InstallLog "step ${STEP} exit=$0"
  ${If} $0 != 0
    DetailPrint "Step failed (code $0)."
    MessageBox MB_OK|MB_ICONSTOP "Setup could not finish this step:$\r$\n${TITLE}$\r$\n$\r$\nThe list of details explains what went wrong. Check your internet connection and run the installer again. Steps that already finished are skipped." /SD IDOK
    Abort
  ${EndIf}
!macroend

; ------------------------------------------------------------------ sections
Section "IMGTidy app" SecApp
  SectionIn RO
  AddSize 450000
  !insertmacro InstallLog "install begin"
  ${If} $DiagnosticMode == 1
    !insertmacro InstallLog "diagnostic wait begin"
    SetOutPath "$WINDIR"
    nsExec::ExecToLog `"$PS" -NoProfile -NonInteractive -Command "1..12 | ForEach-Object { Write-Output $$_; Start-Sleep -Seconds 5 }"`
    Pop $0
    !insertmacro InstallLog "diagnostic wait exit=$0"
    ${If} $0 != 0
      Abort
    ${EndIf}
    StrCpy $InstallOK 1
    Goto diagnostic_done
  ${EndIf}
  Call CheckAppClosed
  ; Do not install over a source checkout or unrelated nonempty directory.
  ${If} ${FileExists} "$INSTDIR\*.*"
  ${AndIfNot} ${FileExists} "$INSTDIR\engine\install.json"
  ${AndIfNot} ${FileExists} "$INSTDIR\engine\bootstrap.ps1"
    MessageBox MB_OK|MB_ICONSTOP "Choose an empty folder or an existing installer-managed IMGTidy installation. Source installations should be updated using the source ZIP." /SD IDOK
    Abort
  ${EndIf}

  ; Adoption of an older runtime is explicit, not inferred from arbitrary files.
  StrCpy $RecordInventory 0
  ${IfNot} ${FileExists} "$INSTDIR\*.*"
    StrCpy $RecordInventory 1
  ${ElseIf} ${FileExists} "$INSTDIR\engine\install.json"
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Refresh the uninstall inventory for this existing IMGTidy installation? Choose Yes only if engine, resources and locales contain installed program files only, not personal files or image folders. Models, library folders and source project files are excluded. Choose No to keep conservative removal." /SD IDNO IDNO inventory_done
    StrCpy $RecordInventory 1
  ${EndIf}
  inventory_done:
  Call CountSteps

  DetailPrint "Copying IMGTidy files ..."
  SetOutPath "$INSTDIR\resources\app\assets"
  File "${SOURCE_ROOT}${SRCSEP}app${SRCSEP}assets${SRCSEP}drag.png"
  File "${SOURCE_ROOT}${SRCSEP}app${SRCSEP}assets${SRCSEP}icon.ico"
  File "${SOURCE_ROOT}${SRCSEP}app${SRCSEP}assets${SRCSEP}icon.png"
  File "${SOURCE_ROOT}${SRCSEP}app${SRCSEP}assets${SRCSEP}mark.png"
  SetOutPath "$INSTDIR\resources\app"
  File "${SOURCE_ROOT}${SRCSEP}app${SRCSEP}main.js"
  File "${SOURCE_ROOT}${SRCSEP}app${SRCSEP}package.json"
  File "${SOURCE_ROOT}${SRCSEP}app${SRCSEP}preload.js"
  SetOutPath "$INSTDIR\resources\app\renderer"
  File "${SOURCE_ROOT}${SRCSEP}app${SRCSEP}renderer${SRCSEP}app.js"
  File "${SOURCE_ROOT}${SRCSEP}app${SRCSEP}renderer${SRCSEP}index.html"
  File "${SOURCE_ROOT}${SRCSEP}app${SRCSEP}renderer${SRCSEP}style.css"
  SetOutPath "$INSTDIR\engine\backend\imgtidy"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}__init__.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}__main__.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}_boot.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}bootstrap.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}cache.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}cli.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}config.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}db.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}diagnostics.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}embstore.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}hfcompat.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}image_duplicates.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}image_library.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}indexer.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}media.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}models.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}report.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}scanner.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}search.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}server.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}sorting.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}person_detection.py"
  File "${SOURCE_ROOT}${SRCSEP}backend${SRCSEP}imgtidy${SRCSEP}svg_decode.py"
  SetOutPath "$INSTDIR\engine"
  File "${SOURCE_ROOT}${SRCSEP}requirements.txt"
  File "${SOURCE_ROOT}${SRCSEP}installer${SRCSEP}bootstrap.ps1"
  File "${SOURCE_ROOT}${SRCSEP}installer${SRCSEP}uninstall-files.ps1"
  File "${SOURCE_ROOT}${SRCSEP}installer${SRCSEP}imgtidy-cli.bat"
  SetOutPath "$INSTDIR\engine\tools"
  File "${SOURCE_ROOT}${SRCSEP}installer${SRCSEP}build${SRCSEP}rcedit-x64.exe"
  File "${SOURCE_ROOT}${SRCSEP}tools${SRCSEP}release-smoke.py"
  SetOutPath "$INSTDIR"
  File "${SOURCE_ROOT}${SRCSEP}LICENSE"
  File "${SOURCE_ROOT}${SRCSEP}THIRD_PARTY_NOTICES.md"
  WriteUninstaller "$INSTDIR\${UNINSTEXE}"
  WriteRegStr HKCU "Software\IMGTidy" "InstallDir" "$INSTDIR"

  !insertmacro RunStep "Download the app window (Electron, about 115 MB)" "electron" ""
  !insertmacro RunStep "Download the package manager (uv, about 20 MB)" "uv" ""
  !insertmacro RunStep "Set up a private copy of Python" "python" ""
  diagnostic_done:
SectionEnd

SectionGroup /e "AI engine (pick one)" SecEngine
  Section "NVIDIA GPU (faster)" SecGPU
  ${If} $DiagnosticMode == 1
    Goto diagnostic_skip
  ${EndIf}
    AddSize 5000000
    !insertmacro RunStep "Download the AI engine (PyTorch with GPU support, about 3 GB)" "torch" "-Torch gpu"
  diagnostic_skip:
  SectionEnd
  Section /o "CPU only" SecCPU
  ${If} $DiagnosticMode == 1
    Goto diagnostic_skip
  ${EndIf}
    AddSize 900000
    !insertmacro RunStep "Download the AI engine (PyTorch, CPU-only, about 250 MB)" "torch" "-Torch cpu"
  diagnostic_skip:
  SectionEnd
SectionGroupEnd

Section "-Libraries" SecLibs
  ${If} $DiagnosticMode == 1
    Goto diagnostic_skip
  ${EndIf}
  AddSize 700000
  ${If} ${SectionIsSelected} ${SecCPU}
    !insertmacro RunStep "Download the remaining libraries (about 400 MB)" "libs" "-Torch cpu"
  ${Else}
    !insertmacro RunStep "Download the remaining libraries (about 400 MB)" "libs" "-Torch gpu"
  ${EndIf}
  diagnostic_skip:
SectionEnd


Section "AI models (download now)" SecModels
  ${If} $DiagnosticMode == 1
    Goto diagnostic_skip
  ${EndIf}
  AddSize 6800000
  !insertmacro RunStep "Download the image AI search models (about 6.2 GB)" "models" ""
  diagnostic_skip:
SectionEnd

Section "Desktop shortcut" SecDesktop
  ${If} $DiagnosticMode == 1
    Goto diagnostic_skip
  ${EndIf}
  SetOutPath "$INSTDIR"
  CreateShortcut "$DESKTOP\IMGTidy.lnk" "$INSTDIR\IMGTidy.exe" "" "$INSTDIR\IMGTidy.exe" 0
  diagnostic_skip:
SectionEnd

Section "-Finish" SecFinish
  ${If} $DiagnosticMode == 1
    Goto diagnostic_skip
  ${EndIf}
  ${If} ${SectionIsSelected} ${SecCPU}
    !insertmacro RunStep "Finish up and check the installation" "finish" "-Torch cpu -RecordInventory $RecordInventory"
  ${Else}
    !insertmacro RunStep "Finish up and check the installation" "finish" "-Torch gpu -RecordInventory $RecordInventory"
  ${EndIf}
  SetOutPath "$INSTDIR"
  CreateShortcut "$SMPROGRAMS\IMGTidy.lnk" "$INSTDIR\IMGTidy.exe" "" "$INSTDIR\IMGTidy.exe" 0

  WriteRegStr HKCU "${UNINSTKEY}" "DisplayName" "IMGTidy"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTKEY}" "Publisher" "${PUBLISHER}"
  WriteRegStr HKCU "${UNINSTKEY}" "DisplayIcon" "$INSTDIR\IMGTidy.exe,0"
  WriteRegStr HKCU "${UNINSTKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTKEY}" "UninstallString" '"$INSTDIR\${UNINSTEXE}"'
  WriteRegStr HKCU "${UNINSTKEY}" "QuietUninstallString" '"$INSTDIR\${UNINSTEXE}" /S'
  WriteRegStr HKCU "${UNINSTKEY}" "URLInfoAbout" "${REPO_URL}"
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTKEY}" "NoRepair" 1
  DetailPrint "Measuring the installed size (this can take a minute) ..."
  ; GetSize prints a line per folder; keep the details list quiet while it runs.
  SetDetailsPrint none
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  SetDetailsPrint both
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${UNINSTKEY}" "EstimatedSize" "$0"
  StrCpy $InstallOK 1
  !insertmacro InstallLog "install complete"
  DetailPrint " "
  DetailPrint "IMGTidy is installed in $INSTDIR"
  diagnostic_skip:
SectionEnd

; ------------------------------------------------------------------ descriptions
!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecApp} "The IMGTidy program, its app window, a private copy of Python and the libraries it needs (about 1.2 GB). It does not use or change any Python you already have."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecEngine} "PyTorch runs the AI search models. Pick the GPU version if this PC has an NVIDIA graphics card."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecGPU} "Uses your NVIDIA graphics card, which makes indexing and search many times faster. About 5 GB installed (3 GB download)."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecCPU} "Works on any PC but indexing is much slower. Fine for small collections. About 0.9 GB installed."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecModels} "OpenCLIP and SigLIP 2 (search by description and picture). About 6.2 GB. If unticked, they download the first time IMGTidy needs them."
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} "Adds a IMGTidy shortcut to your desktop. A Start menu shortcut is always created."
!insertmacro MUI_FUNCTION_DESCRIPTION_END

; ------------------------------------------------------------------ install callbacks
Function InstallWelcomeShown
  !insertmacro InstallLog "welcome shown"
FunctionEnd

Function .onInit
  System::Call 'kernel32::GetCurrentProcessId() i .r0'
  StrCpy $SetupLog "$TEMP\IMGTidy-M34-8-1-$0.log"
  !insertmacro InstallLog "init PID=$0 EXE=$EXEPATH"
  System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Local\IMGTidySetupM348") p .r0 ?e'
  Pop $1
  StrCpy $SetupMutex $0
  ${If} $1 == 183
    !insertmacro InstallLog "duplicate instance blocked"
    MessageBox MB_OK|MB_ICONEXCLAMATION "Another IMGTidy setup is already running."
    Abort
  ${EndIf}
  StrCpy $DiagnosticMode 0
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/DIAGNOSTIC" $1
  ${IfNot} ${Errors}
    StrCpy $DiagnosticMode 1
    MessageBox MB_OK "Diagnostic mode: no program files will be installed. Setup will simulate a one-minute step."
  ${EndIf}
  ${IfNot} ${RunningX64}
    MessageBox MB_OK|MB_ICONSTOP "IMGTidy needs 64-bit Windows." /SD IDOK
    Abort
  ${EndIf}
  ${IfNot} ${AtLeastWin10}
    MessageBox MB_OK|MB_ICONSTOP "IMGTidy needs Windows 10 or newer." /SD IDOK
    Abort
  ${EndIf}
  !insertmacro FindPowerShell
  StrCpy $InstallOK 0

  ; Pick the AI engine that fits this PC.
  StrCpy $EngineChoice ${SecGPU}
  nsExec::ExecToStack `"$PS" -NoProfile -NonInteractive -Command "if (Get-CimInstance Win32_VideoController | Where-Object { $$_.Name -match 'NVIDIA' }) { 'NVIDIA' } else { 'NONE' }"`
  Pop $0
  Pop $1
  StrCpy $2 $1 6
  ${If} $2 != "NVIDIA"
    !insertmacro UnselectSection ${SecGPU}
    !insertmacro SelectSection ${SecCPU}
    StrCpy $EngineChoice ${SecCPU}
  ${EndIf}
FunctionEnd

Function .onSelChange
  !insertmacro StartRadioButtons $EngineChoice
    !insertmacro RadioButton ${SecGPU}
    !insertmacro RadioButton ${SecCPU}
  !insertmacro EndRadioButtons
FunctionEnd

Function .onVerifyInstDir
  ; Refuse drive roots and folders with characters that break Python tools.
  StrLen $0 "$INSTDIR"
  ${If} $0 < 4
    Abort
  ${EndIf}
FunctionEnd

Function CountSteps
  StrCpy $StepNo 0
  StrCpy $StepTotal 6          ; app window, uv, Python, AI engine, libraries, finishing
  ${If} ${SectionIsSelected} ${SecModels}
    IntOp $StepTotal $StepTotal + 1
  ${EndIf}
FunctionEnd

Function FinishShow
  ${If} $DiagnosticMode == 1
    ShowWindow $mui.FinishPage.Run 0
  ${ElseIf} $InstallOK != 1
    ShowWindow $mui.FinishPage.Run 0
  ${EndIf}
FunctionEnd

Function .onInstFailed
  !insertmacro InstallLog "installation failed"
FunctionEnd
Function .onInstSuccess
  !insertmacro InstallLog "installation success callback"
FunctionEnd
Function InstallAbortLog
  !insertmacro InstallLog "user abort callback"
FunctionEnd
Function .onGUIEnd
  !insertmacro InstallLog "GUI end"
  System::Call 'kernel32::CloseHandle(p $SetupMutex)'
FunctionEnd

; ------------------------------------------------------------------ uninstaller
Function un.ConfirmShown
  !insertmacro SessionLog "uninstall confirmation shown"
FunctionEnd

Function un.onInit
  !insertmacro SessionLog "uninstall init"
FunctionEnd

Section "un.IMGTidy program" UnSecApp
  SectionIn RO
  !insertmacro SessionLog "uninstall begin"
  Call un.CheckAppClosed
  ; Legacy installations lack a trustworthy inventory. Preserve their files.
  ${If} ${FileExists} "$INSTDIR\engine\uninstall-manifest.json"
    StrCpy $ModelRemovalArg ""
    ${If} ${FileExists} "$INSTDIR\models\*.*"
      MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Also remove downloaded AI models from the private models\hub and models\torch caches? This may reclaim several GB but models will need to be downloaded again. Choose Yes only if those caches contain no personal files. Choose No to keep them. Library data and settings are not selected for removal." /SD IDNO IDNO keep_models
      StrCpy $ModelRemovalArg "-RemoveModels"
      keep_models:
    ${EndIf}
    !insertmacro SessionLog "uninstall model choice $ModelRemovalArg"
    !insertmacro FindPowerShell
    InitPluginsDir
    SetOutPath "$PLUGINSDIR"
    File "${SOURCE_ROOT}${SRCSEP}installer${SRCSEP}uninstall-files.ps1"
    ; The plugin directory contains native DLLs, including System.dll.
    ; Do not use it as the working directory of the managed compiler.
    SetOutPath "$WINDIR"
    !insertmacro SessionLog "uninstall helper launch"
    nsExec::ExecToLog `"$PS" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$PLUGINSDIR\uninstall-files.ps1" -Root "$INSTDIR" $ModelRemovalArg`
    Pop $0
    ${If} $0 != 0
      !insertmacro SessionLog "uninstall helper failed"
      MessageBox MB_OK|MB_ICONSTOP "Some installed files could not be removed. See the details; retry after closing IMGTidy." /SD IDOK
      Abort
    ${EndIf}
  ${Else}
    MessageBox MB_OK|MB_ICONEXCLAMATION "No trusted uninstall inventory. Only the launcher and shortcuts will be removed; dependencies will remain. Reinstall and accept the inventory repair for full program removal." /SD IDOK
    DetailPrint "Legacy install: no file inventory; dependencies retained for safety."
  ${EndIf}
  Delete "$DESKTOP\IMGTidy.lnk"
  Delete "$SMPROGRAMS\IMGTidy.lnk"
  ; Never recursively delete user-configurable locations.
  Delete "$INSTDIR\IMGTidy.exe"
  Delete "$INSTDIR\${UNINSTEXE}"
  DetailPrint "Library, settings and unrecorded or modified program files retained."
  ${If} $ModelRemovalArg == ""
    DetailPrint "Downloaded models retained."
  ${EndIf}
  DeleteRegKey HKCU "${UNINSTKEY}"
  DeleteRegKey HKCU "Software\IMGTidy"
  !insertmacro SessionLog "uninstall complete"
SectionEnd

