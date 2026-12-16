Unicode true
Name "Q-Studio"
OutFile "${INSTALLER}"
RequestExecutionLevel user
!ifndef INSTALLER_COMPRESSOR
  !define INSTALLER_COMPRESSOR lzma
!endif
SetCompressor /SOLID ${INSTALLER_COMPRESSOR}
ShowInstDetails show
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "Q-Studio"
VIAddVersionKey "CompanyName" "QIRIS Private Limited"
VIAddVersionKey "FileDescription" "Q-Studio Offline Desktop Installer"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "QIRIS Private Limited"

!include "x64.nsh"
!include "MUI2.nsh"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\Q-Studio"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Function .onInit
  ${IfNot} ${IsNativeAMD64}
    MessageBox MB_ICONSTOP "This installer requires an x64 Windows device." /SD IDOK
    SetErrorLevel 1
    Quit
  ${EndIf}
  SetRegView 64
  SetShellVarContext current
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\Q-Studio"
FunctionEnd

Section "Q-Studio"
  SetOutPath "$INSTDIR"
  ClearErrors
  File /r "${APP_FILES}"
  IfErrors install_failed
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  IfErrors install_failed
  CreateShortcut "$SMPROGRAMS\Q-Studio.lnk" "$INSTDIR\Q-Studio.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "Q-Studio"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "QIRIS Private Limited"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" "$INSTDIR\Q-Studio.exe"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
  IfErrors install_failed done
  install_failed:
    Abort "Installation could not be completed. Close Q-Studio and retry."
  done:
SectionEnd

Section "Uninstall"
  SetRegView 64
  SetShellVarContext current
  StrCmp "$INSTDIR" "$LOCALAPPDATA\Programs\Q-Studio" 0 invalid_path
  IfFileExists "$INSTDIR\Q-Studio.exe" 0 invalid_path
  SetOutPath "$TEMP"
  ClearErrors
  RMDir /r "$INSTDIR"
  IfErrors removal_failed
  Delete "$SMPROGRAMS\Q-Studio.lnk"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
  Goto done
  invalid_path:
    Abort "The Q-Studio installation folder could not be verified."
  removal_failed:
    Abort "Q-Studio could not be fully removed. Close it and retry."
  done:
SectionEnd
