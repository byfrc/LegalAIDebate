Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
Name "法学 AI 辩体 v1.5.1"
!ifndef OUTPUT_FILE
!define OUTPUT_FILE "../windows/LegalAIDebate-v1.5.1-windows-x64-setup.exe"
!endif
OutFile "${OUTPUT_FILE}"
InstallDir "$LOCALAPPDATA\Programs\LegalAIDebate"
RequestExecutionLevel user
SetCompressor lzma
SetCompressorDictSize 32
ShowInstDetails show
ShowUninstDetails show
VIProductVersion "1.5.1.0"
VIAddVersionKey "ProductName" "LegalAIDebate"
VIAddVersionKey "ProductVersion" "1.5.1"
VIAddVersionKey "FileVersion" "1.5.1.0"
VIAddVersionKey "FileDescription" "LegalAIDebate Windows x64 安装程序"
VIAddVersionKey "LegalCopyright" "LegalAIDebate"
!define MUI_ICON "${__FILEDIR__}/../icons/JiXiaobai.ico"
!define MUI_UNICON "${__FILEDIR__}/../icons/JiXiaobai.ico"
!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\LegalAIDebate.exe"
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"
Function .onInit
  ${IfNot} ${IsNativeAMD64}
    MessageBox MB_ICONSTOP "此版本需要 64 位 Intel 或 AMD 处理器的 Windows。"
    Abort
  ${EndIf}
  SetRegView 64
  SetShellVarContext current
  StrCpy $INSTDIR "$LOCALAPPDATA\Programs\LegalAIDebate"
FunctionEnd
Section "安装"
  ReadRegStr $0 HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\LegalAIDebate" "InstallLocation"
  ${If} $0 != ""
    IfFileExists "$INSTDIR\LegalAIDebate.exe" 0 +4
    ClearErrors
    Rename "$INSTDIR\LegalAIDebate.exe" "$INSTDIR\LegalAIDebate.previous"
    IfErrors running
  ${EndIf}
  SetOutPath "$INSTDIR"
  File /r "payload/*"
  SetCompress off
  File "/oname=OllamaSetup.exe" "../release-assets/OllamaSetup.exe"
  SetCompress auto
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\法学 AI 辩体.lnk" "$INSTDIR\LegalAIDebate.exe"
  CreateShortcut "$DESKTOP\法学 AI 辩体.lnk" "$INSTDIR\LegalAIDebate.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\LegalAIDebate" "DisplayName" "法学 AI 辩体"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\LegalAIDebate" "DisplayVersion" "1.5.1"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\LegalAIDebate" "DisplayIcon" "$INSTDIR\LegalAIDebate.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\LegalAIDebate" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\LegalAIDebate" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  Delete "$INSTDIR\LegalAIDebate.previous"
  Goto done
  running:
    MessageBox MB_ICONSTOP "请退出正在使用的法学 AI 辩体，再运行安装程序。"
    Abort
  done:
SectionEnd
Section "Uninstall"
  SetRegView 64
  SetShellVarContext current
  ReadRegStr $0 HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\LegalAIDebate" "InstallLocation"
  StrCmp "$0" "$INSTDIR" +2
  Abort
  Delete "$INSTDIR\LegalAIDebate.exe"
  IfFileExists "$INSTDIR\LegalAIDebate.exe" 0 +3
  MessageBox MB_ICONSTOP "请先关闭法学 AI 辩体，再卸载。"
  Abort
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\service"
  RMDir /r "$INSTDIR\frontend"
  Delete "$INSTDIR\Microsoft.Web.WebView2.Core.dll"
  Delete "$INSTDIR\Microsoft.Web.WebView2.WinForms.dll"
  Delete "$INSTDIR\WebView2Loader.dll"
  Delete "$INSTDIR\WebView2-LICENSE.txt"
  Delete "$INSTDIR\WebView2-NOTICE.txt"
  Delete "$INSTDIR\OllamaSetup.exe"
  Delete "$INSTDIR\MicrosoftEdgeWebview2Setup.exe"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  Delete "$DESKTOP\法学 AI 辩体.lnk"
  Delete "$SMPROGRAMS\法学 AI 辩体.lnk"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\LegalAIDebate"
SectionEnd
