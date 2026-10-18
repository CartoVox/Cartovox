Unicode True
!include "MUI2.nsh"

!ifndef APP_VERSION
  !define APP_VERSION "0.9.12"
!endif
; What Windows shows as the version in its installed-apps list. From
; Delta V2 on people see the release name; the number stays in the
; file-version fields, which Windows requires to be numeric.
!ifndef RELEASE_NAME
  !define RELEASE_NAME "Delta V11"
!endif
!ifndef SOURCE_DIR
  !error "SOURCE_DIR must point to the frozen CartoVox folder"
!endif
!ifndef OUTPUT_FILE
  !define OUTPUT_FILE "CartoVox-Setup.exe"
!endif
!ifndef ICON_FILE
  !error "ICON_FILE must point to the generated CartoVox ICO"
!endif
!ifndef LICENSE_FILE
  !error "LICENSE_FILE must point to the plain-text CartoVox EULA"
!endif

Name "CartoVox"
OutFile "${OUTPUT_FILE}"
Icon "${ICON_FILE}"
UninstallIcon "${ICON_FILE}"
InstallDir "$LOCALAPPDATA\Programs\CartoVox"
InstallDirRegKey HKCU "Software\CartoVox" "InstallDirectory"
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\CartoVox.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Open CartoVox"
!insertmacro MUI_PAGE_WELCOME
; The terms the tester accepts. Windows requires an explicit accept/decline
; before the installer will continue, which is the assent the EULA records.
!insertmacro MUI_PAGE_LICENSE "${LICENSE_FILE}"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  atlas_running:
    ; Updating files beneath a live one-folder application can leave the old
    ; Python service paired with new dashboard assets. Require a clean process
    ; boundary instead of allowing a subtly mixed installation.
    FindWindow $0 "" "CartoVox"
    StrCmp $0 0 atlas_ready
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION \
      "CartoVox is still running.$\r$\n$\r$\nFinish or cancel any world generation, fully close CartoVox, then choose Retry." \
      IDRETRY atlas_running IDCANCEL atlas_cancel
  atlas_cancel:
    Abort
  atlas_ready:
FunctionEnd

Section "CartoVox" SEC_MAIN
  SetShellVarContext current
  SetOutPath "$INSTDIR"
  File /r "${SOURCE_DIR}\*"
  ; The frozen build already carries EULA.md and THIRD-PARTY-NOTICES.md under
  ; _internal, where PyInstaller 6 places data files (see desktop/build/cartovox.spec), so `File /r` above has copied
  ; them. Nothing extra to do here, but the installer asserts they arrived so
  ; a build that drops them fails loudly rather than shipping without terms.
  IfFileExists "$INSTDIR\_internal\EULA.md" +3 0
    MessageBox MB_ICONSTOP "This build is missing its licence documents and cannot be installed."
    Abort
  IfFileExists "$INSTDIR\_internal\THIRD-PARTY-NOTICES.md" +3 0
    MessageBox MB_ICONSTOP "This build is missing its third-party notices and cannot be installed."
    Abort

  CreateDirectory "$SMPROGRAMS\CartoVox"
  CreateShortcut "$SMPROGRAMS\CartoVox\CartoVox.lnk" "$INSTDIR\CartoVox.exe"
  CreateShortcut "$DESKTOP\CartoVox.lnk" "$INSTDIR\CartoVox.exe"
  WriteUninstaller "$INSTDIR\Uninstall CartoVox.exe"

  WriteRegStr HKCU "Software\CartoVox" "InstallDirectory" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\CartoVox" "DisplayName" "CartoVox"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\CartoVox" "DisplayVersion" "${RELEASE_NAME}"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\CartoVox" "Publisher" "CartoVox Project"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\CartoVox" "UninstallString" '"$INSTDIR\Uninstall CartoVox.exe"'
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\CartoVox" "NoModify" 1
  WriteRegDWORD HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\CartoVox" "NoRepair" 1
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  Delete "$DESKTOP\CartoVox.lnk"
  Delete "$SMPROGRAMS\CartoVox\CartoVox.lnk"
  RMDir "$SMPROGRAMS\CartoVox"
  RMDir /r "$INSTDIR"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\CartoVox"
  DeleteRegKey HKCU "Software\CartoVox"
  ; Worlds live in a separate per-user data folder and are intentionally kept.
SectionEnd
