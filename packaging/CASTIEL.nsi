Unicode true
RequestExecutionLevel user
!include "MUI2.nsh"
!include "x64.nsh"
!include "LogicLib.nsh"
!ifndef APP_DIR
  !error "APP_DIR must point to staged PyInstaller directory"
!endif
!ifndef MODEL_FILE
  !error "MODEL_FILE must point to the SHA256-verified GGUF"
!endif
!ifndef OUTPUT_FILE
  !error "OUTPUT_FILE is required"
!endif
Var AppLock
!define PRODUCT "CASTIEL"
!define VERSION "0.1.0"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\CASTIEL"
Name "${PRODUCT}"
OutFile "${OUTPUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\CASTIEL"
CRCCheck force
SetCompressor lzma
!define MUI_ICON "..\assets\interface\icon\castiel.ico"
!define MUI_UNICON "..\assets\interface\icon\castiel.ico"
!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\app\CASTIEL.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Запустить CASTIEL"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "Russian"
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  SetShellVarContext current
  SetRegView 64
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\CASTIEL"
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "CASTIEL requires 64-bit Windows."
    Abort
  ${EndIf}
  # Atomic lock: blocks a new packaged instance during extraction.
  System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Local\CASTIEL.InstalledApp.v1") p.r0 ?e'
  Pop $1
  ${If} $0 == 0
  ${OrIf} $1 == 183
    ${If} $0 != 0
      System::Call 'kernel32::CloseHandle(p r0)'
    ${EndIf}
    MessageBox MB_ICONEXCLAMATION "Закройте CASTIEL через меню значка в трее и повторите установку."
    Abort
  ${EndIf}
  StrCpy $AppLock $0
FunctionEnd

Section "CASTIEL"
  # Application binaries and resources only; personal data and models are separate.
  # Recover the previous application if a prior update was interrupted.
  IfFileExists "$INSTDIR\app\CASTIEL.exe" stage_begin
  IfFileExists "$INSTDIR\_app_previous\CASTIEL.exe" 0 stage_begin
  Rename "$INSTDIR\_app_previous" "$INSTDIR\app"
stage_begin:
  RMDir /r "$INSTDIR\_app_stage"
  SetOutPath "$INSTDIR\_app_stage"
  SetOverwrite on
  ClearErrors
  File /r "${APP_DIR}\*"
  IfErrors app_failed
  IfFileExists "$INSTDIR\_app_stage\CASTIEL.exe" 0 app_failed
  # The GGUF is part of the one-file offline installer. Never overwrite an
  # existing local model. Extract into a staging directory and move on success.
  CreateDirectory "$LOCALAPPDATA\CASTIEL\models"
  IfFileExists "$LOCALAPPDATA\CASTIEL\models\qwen3-0.6b-q4_k_m.gguf" model_done
  SetOutPath "$INSTDIR\_model_stage"
  SetCompress off
  ClearErrors
  File /oname=qwen3-0.6b-q4_k_m.gguf "${MODEL_FILE}"
  SetCompress auto
  IfErrors model_failed
  ClearErrors
  FileOpen $1 "$INSTDIR\_model_stage\qwen3-0.6b-q4_k_m.gguf" r
  IfErrors model_failed
  FileSeek $1 0 END $2
  FileClose $1
  StrCmp $2 "484220320" +2
    Goto model_failed
  # Preserve any existing model that appeared after extraction.
  IfFileExists "$LOCALAPPDATA\CASTIEL\models\qwen3-0.6b-q4_k_m.gguf" model_cleanup
  ClearErrors
  Rename "$INSTDIR\_model_stage\qwen3-0.6b-q4_k_m.gguf" "$LOCALAPPDATA\CASTIEL\models\qwen3-0.6b-q4_k_m.gguf"
  IfErrors model_failed
model_cleanup:
  SetOutPath "$INSTDIR"
  Delete "$INSTDIR\_model_stage\qwen3-0.6b-q4_k_m.gguf"
  RMDir "$INSTDIR\_model_stage"
  Goto model_done
model_failed:
  SetOutPath "$INSTDIR"
  Delete "$INSTDIR\_model_stage\qwen3-0.6b-q4_k_m.gguf"
  RMDir "$INSTDIR\_model_stage"
  MessageBox MB_ICONSTOP "Не удалось подготовить локальную модель. Освободите место на диске и повторите установку."
  Abort
model_done:
  # Commit binary-only update after extraction/model staging succeeded.
  SetOutPath "$INSTDIR"
  RMDir /r "$INSTDIR\_app_previous"
  IfFileExists "$INSTDIR\app\*.*" 0 promote_app
  ClearErrors
  Rename "$INSTDIR\app" "$INSTDIR\_app_previous"
  IfErrors app_failed
promote_app:
  ClearErrors
  Rename "$INSTDIR\_app_stage" "$INSTDIR\app"
  IfErrors restore_app
  RMDir /r "$INSTDIR\_app_previous"
  Goto app_ready
restore_app:
  IfFileExists "$INSTDIR\_app_previous\CASTIEL.exe" 0 app_failed
  Rename "$INSTDIR\_app_previous" "$INSTDIR\app"
app_failed:
  SetOutPath "$INSTDIR"
  RMDir /r "$INSTDIR\_app_stage"
  MessageBox MB_ICONSTOP "Не удалось обновить приложение. Проверьте свободное место и повторите установку."
  Abort
app_ready:
  CreateDirectory "$LOCALAPPDATA\CASTIEL\data"
  CreateDirectory "$LOCALAPPDATA\CASTIEL\config"
  CreateDirectory "$LOCALAPPDATA\CASTIEL\documents"
  SetOutPath "$INSTDIR"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateDirectory "$SMPROGRAMS\CASTIEL"
  CreateShortcut "$SMPROGRAMS\CASTIEL\CASTIEL.lnk" "$INSTDIR\app\CASTIEL.exe" "" "$INSTDIR\app\CASTIEL.exe"
  CreateShortcut "$SMPROGRAMS\CASTIEL\Удалить CASTIEL.lnk" "$INSTDIR\Uninstall.exe"
  CreateShortcut "$DESKTOP\CASTIEL.lnk" "$INSTDIR\app\CASTIEL.exe" "" "$INSTDIR\app\CASTIEL.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "CASTIEL"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\app\CASTIEL.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
  # Release lock before the optional Launch button on Finish page.
  System::Call 'kernel32::CloseHandle(p $AppLock)'
  StrCpy $AppLock 0
SectionEnd

Function un.onInit
  SetShellVarContext current
  SetRegView 64
  # Guard against relocation of the uninstaller to another folder.
  StrCmp "$INSTDIR" "$LOCALAPPDATA\Programs\CASTIEL" +3
    MessageBox MB_ICONSTOP "Неверная папка удаления."
    Abort
  System::Call 'kernel32::CreateMutexW(p 0, i 0, w "Local\CASTIEL.InstalledApp.v1") p.r0 ?e'
  Pop $1
  ${If} $0 == 0
  ${OrIf} $1 == 183
    ${If} $0 != 0
      System::Call 'kernel32::CloseHandle(p r0)'
    ${EndIf}
    MessageBox MB_ICONEXCLAMATION "Закройте CASTIEL через меню в трее перед удалением."
    Abort
  ${EndIf}
  StrCpy $AppLock $0
FunctionEnd

Section "Uninstall"
  # No recursive removal of the persistent CASTIEL workspace.
  Delete "$DESKTOP\CASTIEL.lnk"
  Delete "$SMPROGRAMS\CASTIEL\CASTIEL.lnk"
  Delete "$SMPROGRAMS\CASTIEL\Удалить CASTIEL.lnk"
  RMDir "$SMPROGRAMS\CASTIEL"
  RMDir /r "$INSTDIR\app"
  RMDir /r "$INSTDIR\_app_stage"
  RMDir /r "$INSTDIR\_app_previous"
  RMDir /r "$INSTDIR\_model_stage"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
SectionEnd
