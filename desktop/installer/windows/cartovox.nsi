Unicode True
!include "MUI2.nsh"
!include "WordFunc.nsh"
!include "FileFunc.nsh"
!include "nsDialogs.nsh"

Var AllUsers
Var AllUsersButton
Var LicenceAccepted

!define WEBVIEW2_CLIENT "Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
!define WEBVIEW2_URL "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
!define WEBVIEW2_SETUP "MicrosoftEdgeWebview2Setup.exe"

!ifndef APP_VERSION
  !define APP_VERSION "1.3.1"
!endif
; What Windows shows as the version in its installed-apps list: people see
; the release name; the number stays in the file-version fields, which
; Windows requires to be numeric.
!ifndef RELEASE_NAME
  !define RELEASE_NAME "CartoVox 1.3.1"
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
!ifndef EULA_VERSION
  !error "EULA_VERSION must match the bundled CartoVox EULA"
!endif
!ifndef EULA_SHA256
  !error "EULA_SHA256 must match the bundled CartoVox EULA"
!endif

Name "CartoVox"
OutFile "${OUTPUT_FILE}"
Icon "${ICON_FILE}"
UninstallIcon "${ICON_FILE}"
InstallDir ""
RequestExecutionLevel user
SetCompressor /SOLID lzma

!define MUI_ABORTWARNING
!define MUI_FINISHPAGE_RUN "$INSTDIR\CartoVox.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Open CartoVox"
Page custom ScopePage ScopeLeave
!insertmacro MUI_PAGE_WELCOME
; The terms the tester accepts. Windows requires an explicit accept/decline
; before the installer will continue, which is the assent the EULA records.
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE LicencePageLeave
!insertmacro MUI_PAGE_LICENSE "${LICENSE_FILE}"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!define MUI_PAGE_CUSTOMFUNCTION_SHOW FinishPageShow
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function LicencePageLeave
  ; The actual licence page, skipped by a silent update.
  StrCpy $LicenceAccepted 1
FunctionEnd

Function ScopePage
  ; The elevated copy already has its scope. A normal setup needs no admin rights.
  StrCmp $AllUsers 1 0 +2
    Abort
  !insertmacro MUI_HEADER_TEXT "Who can use CartoVox?" "Choose who can open the installed app on this PC."
  nsDialogs::Create 1018
  Pop $0
  ${NSD_CreateRadioButton} 0 12u 100% 16u "Install just for me"
  Pop $0
  ${NSD_Check} $0
  ${NSD_CreateRadioButton} 0 36u 100% 16u "Install for anyone on this PC"
  Pop $AllUsersButton
  ${NSD_CreateLabel} 10u 59u 90% 42u "Anyone on this PC can open the app. Requires administrator approval. On the next pages you can choose Program Files or a folder on another drive."
  Pop $0
  nsDialogs::Show
FunctionEnd

Function ScopeLeave
  ${NSD_GetState} $AllUsersButton $0
  StrCmp $0 ${BST_CHECKED} 0 done
  ClearErrors
  ExecShellWait "runas" "$EXEPATH" "/AllUsers" SW_SHOWNORMAL $0
  IfErrors denied
  SetErrorLevel $0
  Quit
  denied:
    MessageBox MB_ICONINFORMATION "Windows did not grant administrator access. Try again or choose Install just for me."
    Abort
  done:
FunctionEnd

Function FinishPageShow
  ; Users start the shared app normally from their own Start menu.
  StrCmp $AllUsers 1 0 done
  ${NSD_Uncheck} $mui.FinishPage.Run
  ShowWindow $mui.FinishPage.Run ${SW_HIDE}
  done:
FunctionEnd

Function .onInit
  SetRegView 32
  StrCpy $AllUsers 0
  StrCpy $LicenceAccepted 0
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/AllUsers" $1
  IfErrors current_user
  UserInfo::GetAccountType
  Pop $0
  StrCmp $0 "Admin" machine
    MessageBox MB_ICONSTOP|MB_OK "All-users setup requires administrator access. Run Setup as administrator or choose Install just for me." /SD IDOK
    SetErrorLevel 740
    Quit
  machine:
    StrCpy $AllUsers 1
    SetShellVarContext all
    ReadRegStr $1 HKLM "Software\CartoVox" "InstallDirectory"
    StrCpy $2 "$PROGRAMFILES64\CartoVox"
    Goto directory
  current_user:
    SetShellVarContext current
    ReadRegStr $1 HKCU "Software\CartoVox" "InstallDirectory"
    StrCpy $2 "$LOCALAPPDATA\Programs\CartoVox"
  directory:
    ; NSIS puts an explicit trailing /D= override in $INSTDIR before .onInit.
    StrCmp $INSTDIR "" 0 atlas_running
    StrCpy $INSTDIR $1
    StrCmp $INSTDIR "" 0 atlas_running
    StrCpy $INSTDIR $2
  atlas_running:
    ; Updating files beneath a live one-folder application can leave the old
    ; Python service paired with new dashboard assets. Require a clean process
    ; boundary instead of allowing a subtly mixed installation.
    ; The app holds this mutex while it runs (desktop/launcher.py
    ; RUNNING_MUTEX); its window title carries the version, so a title
    ; match cannot find it.
    System::Call 'kernel32::OpenMutexW(i 0x00100000, i 0, w "Local\CartoVoxRunning") p .r0'
    StrCmp $0 0 atlas_ready
    System::Call 'kernel32::CloseHandle(p r0)'
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION \
      "CartoVox is still running.$\r$\n$\r$\nFinish or cancel any world generation, fully close CartoVox, then choose Retry." \
      /SD IDCANCEL IDRETRY atlas_running IDCANCEL atlas_cancel
  atlas_cancel:
    Abort
  atlas_ready:
FunctionEnd

; Return 1 if either Evergreen registration has a version greater than zero.
Function HasWebView2
  SetRegView 32
  StrCmp $AllUsers 1 machine_runtime
  ReadRegStr $0 HKCU "${WEBVIEW2_CLIENT}" "pv"
  ${VersionCompare} "$0" "0.0.0.0" $1
  StrCmp $1 1 present
  machine_runtime:
  ReadRegStr $0 HKLM "${WEBVIEW2_CLIENT}" "pv"
  ${VersionCompare} "$0" "0.0.0.0" $1
  StrCmp $1 1 present
  Push 0
  Return
  present:
    Push 1
FunctionEnd

Function OfferWebView2
  ; Silent updates must work offline and cannot ask for download consent.
  IfSilent done
  Call HasWebView2
  Pop $0
  StrCmp $0 1 done
  MessageBox MB_YESNO|MB_ICONQUESTION \
    "CartoVox needs Microsoft Edge WebView2 to display its windows. Download and install the runtime from Microsoft now?$\r$\n$\r$\nChoose No to finish CartoVox setup and install WebView2 later." IDNO done

  InitPluginsDir
  SetOutPath "$PLUGINSDIR"
  download:
    Delete "$PLUGINSDIR\${WEBVIEW2_SETUP}"
    DetailPrint "Downloading Microsoft Edge WebView2 setup..."
    System::Call 'urlmon::URLDownloadToFileW(p 0, w "${WEBVIEW2_URL}", w "$PLUGINSDIR\${WEBVIEW2_SETUP}", i 0, p 0) i .r0'
    StrCpy $2 "The download from Microsoft failed. Check your internet connection."
    StrCmp $0 0 verify failed
  verify:
    ; A relative literal path keeps the user's temp directory out of PowerShell code.
    StrCpy $2 "Windows could not verify the Microsoft signature on the download."
    ClearErrors
    ExecWait `"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NoLogo -NonInteractive -WindowStyle Hidden -Command "$$ErrorActionPreference = 'Stop'; $$s = Get-AuthenticodeSignature -LiteralPath '.\${WEBVIEW2_SETUP}'; if ($$s.Status -ne 'Valid' -or $$s.SignerCertificate.GetNameInfo('SimpleName', $$false) -ne 'Microsoft Corporation') { exit 1 }; exit 0"` $0
    IfErrors failed
    StrCmp $0 0 install failed
  install:
    DetailPrint "Installing Microsoft Edge WebView2..."
    ClearErrors
    ExecWait '"$PLUGINSDIR\${WEBVIEW2_SETUP}" /silent /install' $3
    IfErrors launch_failed
    Call HasWebView2
    Pop $0
    StrCmp $0 1 done
    StrCpy $2 "WebView2 is still missing after Microsoft setup finished (exit code $3)."
    Goto failed
  launch_failed:
    StrCpy $2 "Windows could not start Microsoft WebView2 setup."
  failed:
    DetailPrint "$2"
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION \
      "$2$\r$\n$\r$\nChoose Retry to try again or Cancel to stop CartoVox setup." IDRETRY download
    SetErrorLevel 1602
    Abort
  done:
FunctionEnd

Function PrepareSharedDirectory
  ; A shared copy must not inherit write access for ordinary accounts from
  ; a data partition. Apply this ACL only to a new, dedicated app folder.
  ReadRegStr $0 HKLM "Software\CartoVox" "InstallDirectory"
  StrCmp $0 $INSTDIR 0 fresh
  IfFileExists "$INSTDIR\CartoVox.exe" done
  fresh:
    ${GetRoot} "$INSTDIR" $0
    StrCmp $INSTDIR $0 unsafe
    StrCmp $INSTDIR "$0\" unsafe
    ClearErrors
    CreateDirectory "$INSTDIR"
    IfErrors unsafe
    System::Call 'kernel32::GetVolumePathNameW(w "$INSTDIR", w .r1, i ${NSIS_MAX_STRLEN}) i .r0'
    StrCmp $0 0 unsafe
    System::Call 'kernel32::GetVolumeInformationW(w r1, p 0, i 0, p 0, p 0, *i .r2, p 0, i 0) i .r0'
    StrCmp $0 0 unsafe
    IntOp $2 $2 & 8 ; FILE_PERSISTENT_ACLS
    StrCmp $2 0 unsafe
    System::Call 'kernel32::GetFileAttributesW(w "$INSTDIR") i .r0'
    IntOp $0 $0 & 0x400 ; FILE_ATTRIBUTE_REPARSE_POINT
    StrCmp $0 0 0 unsafe
    ${DirState} "$INSTDIR" $0
    StrCmp $0 0 0 unsafe
    ; Administrators own the directory. SYSTEM and administrators can
    ; modify it; ordinary users can read and run the inherited payload.
    System::Call 'advapi32::ConvertStringSecurityDescriptorToSecurityDescriptorW(w "O:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FRFX;;;BU)", i 1, *p .r1, p 0) i .r0'
    StrCmp $0 0 unsafe
    System::Call 'advapi32::SetFileSecurityW(w "$INSTDIR", i 0x80000005, p r1) i .r0'
    System::Call 'kernel32::LocalFree(p r1)'
    StrCmp $0 0 unsafe
    ${DirState} "$INSTDIR" $0
    StrCmp $0 0 done
  unsafe:
    MessageBox MB_OK|MB_ICONSTOP "Setup could not secure this shared program folder. Choose a dedicated empty folder on a Windows drive that supports file permissions." /SD IDOK
    SetErrorLevel 5
    Abort
  done:
FunctionEnd

; A shared executable can be in use in a different Windows session, where
; the launcher's Local mutex is invisible. Check before changing any files.
!macro CheckSharedAppClosed
  shared_retry:
    IfFileExists "$INSTDIR\CartoVox.exe" 0 shared_ready
    System::Call 'kernel32::CreateFileW(w "$INSTDIR\CartoVox.exe", i 0x40000000, i 0, p 0, i 3, i 0, p 0) p .r0'
    StrCmp $0 -1 shared_locked
    System::Call 'kernel32::CloseHandle(p r0)'
    Goto shared_ready
  shared_locked:
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Setup needs exclusive access to CartoVox. Close it in all Windows accounts and choose Retry." /SD IDCANCEL IDRETRY shared_retry
    SetErrorLevel 32
    Abort
  shared_ready:
!macroend

Section "CartoVox" SEC_MAIN
  ; Only upgrade a populated directory registered in this same scope. A
  ; personal copy whose registration was lost is upgraded too: two personal
  ; copies share one registry key, so uninstalling one orphans the other,
  ; which then could be neither upgraded nor uninstalled (1.1.3). Installing
  ; registers it again. A shared copy keeps the strict rule, because its
  ; folder permissions cannot be vouched for once it is unregistered.
  ReadRegStr $0 SHCTX "Software\CartoVox" "InstallDirectory"
  StrCmp $0 $INSTDIR directory_ready
  ${DirState} "$INSTDIR" $0
  StrCmp $0 1 0 directory_ready
  StrCmp $AllUsers 1 refuse_directory
  IfFileExists "$INSTDIR\CartoVox.exe" 0 refuse_directory
  IfFileExists "$INSTDIR\Uninstall CartoVox.exe" 0 refuse_directory
  IfFileExists "$INSTDIR\_internal\*.*" directory_ready refuse_directory
  refuse_directory:
    MessageBox MB_ICONSTOP|MB_OK "$INSTDIR is not empty and is not a CartoVox installation for the same users.$\r$\n$\r$\nChoose an empty folder for CartoVox, or the folder of an existing installation for the same users." /SD IDOK
    SetErrorLevel 1603
    Abort
  directory_ready:
  StrCmp $AllUsers 1 0 app_ready
  Call PrepareSharedDirectory
  !insertmacro CheckSharedAppClosed
  app_ready:
  Call OfferWebView2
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

  WriteRegStr SHCTX "Software\CartoVox" "InstallDirectory" "$INSTDIR"
  ; Commit the interactive page's assent in the same scope as this install.
  StrCmp $LicenceAccepted 1 0 licence_recorded
  WriteRegStr SHCTX "Software\CartoVox" "AcceptedEulaDirectory" "$INSTDIR"
  WriteRegStr SHCTX "Software\CartoVox" "AcceptedEulaSha256" "${EULA_SHA256}"
  WriteRegStr SHCTX "Software\CartoVox" "AcceptedEulaVersion" "${EULA_VERSION}"
  licence_recorded:
  WriteRegStr SHCTX "Software\Microsoft\Windows\CurrentVersion\Uninstall\CartoVox" "DisplayName" "CartoVox"
  WriteRegStr SHCTX "Software\Microsoft\Windows\CurrentVersion\Uninstall\CartoVox" "DisplayVersion" "${RELEASE_NAME}"
  WriteRegStr SHCTX "Software\Microsoft\Windows\CurrentVersion\Uninstall\CartoVox" "Publisher" "CartoVox Project"
  WriteRegStr SHCTX "Software\Microsoft\Windows\CurrentVersion\Uninstall\CartoVox" "UninstallString" '"$INSTDIR\Uninstall CartoVox.exe"'
  WriteRegDWORD SHCTX "Software\Microsoft\Windows\CurrentVersion\Uninstall\CartoVox" "NoModify" 1
  WriteRegDWORD SHCTX "Software\Microsoft\Windows\CurrentVersion\Uninstall\CartoVox" "NoRepair" 1

  ; A double-clicked .cartovox project opens in CartoVox (an open window
  ; takes it, see desktop/launcher.py _hand_over). Registration follows the chosen installation scope.
  WriteRegStr SHCTX "Software\Classes\.cartovox" "" "CartoVox.Project"
  WriteRegStr SHCTX "Software\Classes\.cartovox" "Content Type" "application/x-cartovox"
  WriteRegStr SHCTX "Software\Classes\CartoVox.Project" "" "CartoVox project"
  WriteRegStr SHCTX "Software\Classes\CartoVox.Project\DefaultIcon" "" '"$INSTDIR\CartoVox.exe",0'
  WriteRegStr SHCTX "Software\Classes\CartoVox.Project\shell\open\command" "" '"$INSTDIR\CartoVox.exe" "%1"'
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
SectionEnd

Function un.onInit
  SetRegView 32
  ReadRegStr $0 HKLM "Software\CartoVox" "InstallDirectory"
  StrCmp $0 $INSTDIR machine_uninstall
  ReadRegStr $0 HKCU "Software\CartoVox" "InstallDirectory"
  StrCmp $0 $INSTDIR 0 unregistered
  SetShellVarContext current
  Return
  machine_uninstall:
    StrCpy $AllUsers 1
    SetShellVarContext all
    UserInfo::GetAccountType
    Pop $0
    StrCmp $0 "Admin" done
    IfSilent needs_admin
    ClearErrors
    ExecShell "runas" "$INSTDIR\Uninstall CartoVox.exe"
    IfErrors needs_admin
    Quit
  needs_admin:
    SetErrorLevel 740
    Quit
  unregistered:
    MessageBox MB_ICONSTOP|MB_OK "This folder is no longer registered as a CartoVox installation." /SD IDOK
    SetErrorLevel 1603
    Quit
  done:
FunctionEnd

Section "Uninstall"
  StrCmp $AllUsers 1 0 app_ready
  !insertmacro CheckSharedAppClosed
  app_ready:
  Delete "$DESKTOP\CartoVox.lnk"
  Delete "$SMPROGRAMS\CartoVox\CartoVox.lnk"
  RMDir "$SMPROGRAMS\CartoVox"
  RMDir /r "$INSTDIR\_internal"
  Delete "$INSTDIR\CartoVox.exe"
  Delete "$INSTDIR\Uninstall CartoVox.exe"
  RMDir "$INSTDIR"
  DeleteRegKey SHCTX "Software\Microsoft\Windows\CurrentVersion\Uninstall\CartoVox"
  DeleteRegKey SHCTX "Software\CartoVox"
  ReadRegStr $0 SHCTX "Software\Classes\.cartovox" ""
  StrCmp $0 "CartoVox.Project" 0 +2
    DeleteRegKey SHCTX "Software\Classes\.cartovox"
  DeleteRegKey SHCTX "Software\Classes\CartoVox.Project"
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
  ; Worlds live in a separate per-user data folder and are intentionally kept.
SectionEnd
