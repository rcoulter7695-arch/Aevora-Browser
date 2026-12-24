Unicode True
Name "Aevora Browser"
VIProductVersion "1.0.0.15"
VIAddVersionKey "ProductName" "Aevora Browser"
VIAddVersionKey "FileDescription" "Aevora Browser Setup"
VIAddVersionKey "FileVersion" "1.0.0-rc15"
VIAddVersionKey "LegalCopyright" "© 2026 Randall Coulter"
VIAddVersionKey "CompanyName" "Randall Coulter"
Icon "win\aegis.ico"
OutFile "../v130/Aevora-1.0.0-rc15-Windows-x64.exe"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\AegisPreview"
SetCompressor zlib
SetCompress auto
!define ARP "Software\Microsoft\Windows\CurrentVersion\Uninstall\AegisBrowser"
Page instfiles
UninstPage uninstConfirm
UninstPage instfiles
Section
SetRegView 64
IfFileExists "$INSTDIR\pythonw.exe" 0 ready
ClearErrors
Rename "$INSTDIR\pythonw.exe" "$INSTDIR\pythonw.aegis-old"
IfErrors busy
Rename "$INSTDIR\pythonw.aegis-old" "$INSTDIR\pythonw.exe"
IfErrors busy ready
busy:
MessageBox MB_OK|MB_ICONEXCLAMATION "Close Aevora and restart Setup. Check folder permissions if this persists."
Abort
ready:
SetOutPath "$INSTDIR"
File /r "win\*"
WriteUninstaller "$INSTDIR\Uninstall.exe"
!include "register.nsh"
WriteRegStr HKCU "${ARP}" "DisplayName" "Aevora Browser"
WriteRegStr HKCU "${ARP}" "DisplayVersion" "1.0.0-rc15"
WriteRegStr HKCU "${ARP}" "Publisher" "Randall Coulter"
WriteRegStr HKCU "${ARP}" "DisplayIcon" "$INSTDIR\aegis.ico"
WriteRegStr HKCU "${ARP}" "InstallLocation" "$INSTDIR"
WriteRegStr HKCU "${ARP}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
WriteRegDWORD HKCU "${ARP}" "NoModify" 1
WriteRegDWORD HKCU "${ARP}" "NoRepair" 1

Delete "$DESKTOP\Aegis Browser.lnk"
Delete "$SMPROGRAMS\Aegis Browser.lnk"
Delete "$SMPROGRAMS\Uninstall Aegis Browser.lnk"
Delete "$DESKTOP\Aegis Preview.lnk"
Delete "$SMPROGRAMS\Aegis Preview.lnk"
Delete "$SMPROGRAMS\Uninstall Aegis Preview.lnk"
CreateShortcut "$DESKTOP\Aevora Browser.lnk" "$INSTDIR\pythonw.exe" '"$INSTDIR\start.py"' "$INSTDIR\aegis.ico"
CreateShortcut "$SMPROGRAMS\Aevora Browser.lnk" "$INSTDIR\pythonw.exe" '"$INSTDIR\start.py"' "$INSTDIR\aegis.ico"
CreateShortcut "$SMPROGRAMS\Uninstall Aevora Browser.lnk" "$INSTDIR\Uninstall.exe"
SectionEnd
Section "Uninstall"
SetOutPath "$TEMP"
SetRegView 64
IfFileExists "$INSTDIR\pythonw.exe" 0 removed
ClearErrors
Delete "$INSTDIR\pythonw.exe"
IfErrors 0 removed
MessageBox MB_OK|MB_ICONEXCLAMATION "Close Aevora Browser and retry uninstall."
SetErrorLevel 1
Abort
removed:
Delete "$DESKTOP\Aegis Browser.lnk"
Delete "$SMPROGRAMS\Aegis Browser.lnk"
Delete "$SMPROGRAMS\Uninstall Aegis Browser.lnk"
Delete "$DESKTOP\Aegis Preview.lnk"
Delete "$SMPROGRAMS\Aegis Preview.lnk"
Delete "$SMPROGRAMS\Uninstall Aegis Preview.lnk"
!include "unregister.nsh"
DeleteRegKey HKCU "${ARP}"
Delete "$DESKTOP\Aevora Browser.lnk"
Delete "$SMPROGRAMS\Aevora Browser.lnk"
Delete "$SMPROGRAMS\Uninstall Aevora Browser.lnk"
!include "files.nsh"
Delete "$INSTDIR\Uninstall.exe"
RMDir "$INSTDIR"
SectionEnd
