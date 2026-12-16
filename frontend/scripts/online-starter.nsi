; Installs nothing on its own. Only the verified Nova Setup may modify Nova.
Unicode true
RequestExecutionLevel user
Name "Nova"
Caption "Nova Online Setup"
OutFile "${OUTPUT}"
SetCompressor /SOLID lzma
ShowInstDetails show
AutoCloseWindow true
!addplugindir /x86-unicode "${PLUGINS}"
!include "${STDUTILS}"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "Nova"
VIAddVersionKey "FileDescription" "Nova Online Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "Nova"
Page instfiles

Section
  InitPluginsDir
  StrCpy $5 "$PLUGINSDIR\${INSTALLER}"
  MessageBox MB_OKCANCEL|MB_ICONINFORMATION "Download Nova ${VERSION} (${DOWNLOAD_MB} MB) and open Setup? You can also use the full offline installer." /SD IDCANCEL IDOK download
  Goto cancelled

  download:
  Delete "$5"
  DetailPrint "Downloading Nova ${VERSION} (${DOWNLOAD_MB} MB)..."
  ; INetC accepts separate timeouts in seconds. /RESUME belongs on the
  ; original transfer so that retry retains the bytes already received.
  INetC::get /USERAGENT "Nova Online Setup" /CONNECTTIMEOUT 30 /RECEIVETIMEOUT 60 \
    /NOCOOKIES /CAPTION "Nova Online Setup" /POPUP "Nova ${VERSION} - ${DOWNLOAD_MB} MB" \
    /CANCELTEXT "Cancel download" /QUESTION "Cancel this download and close Nova Setup?" \
    /RESUME "Download interrupted. Check your connection and choose Retry to resume." \
    "${URL}" "$5" /END
  Pop $0
  StrCmp $0 "Cancelled" cancelled
  StrCmp $0 "OK" verify
  MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "Could not download Nova ($0). Check your connection and free disk space (~4 GB recommended). Retry starts a fresh download. You can also use the offline installer." /SD IDCANCEL IDRETRY download
  Goto cancelled

  verify:
  DetailPrint "Verifying the Nova installer..."
  ; Metadata-only handle with FILE_SHARE_READ. Other readers can verify and
  ; launch the file while writes and deletes are denied through child exit.
  System::Call 'kernel32::CreateFileW(w r5, i 0, i 1, p 0, i 3, i 0, p 0) p.r3'
  StrCmp $3 "-1" rejected
  ClearErrors
  FileOpen $1 "$5" r
  IfErrors unlockRejected
  FileSeek $1 0 END $2
  FileClose $1
  IfErrors unlockRejected
  StrCmp $2 "${SIZE}" 0 unlockRejected
  ${StdUtils.HashFile} $4 "SHA2-512" "$5"
  StrCmp $4 "${SHA512}" verified

  unlockRejected:
  System::Call 'kernel32::CloseHandle(p r3)'

  rejected:
  MessageBox MB_RETRYCANCEL|MB_ICONSTOP "The download could not be verified. Nova Setup has not run. Retry or download the offline installer." /SD IDCANCEL IDRETRY download
  Goto cancelled

  verified:
  DetailPrint "Download verified. Opening Nova Setup..."
  SetOutPath "$TEMP"
  ClearErrors
  ExecWait '"$5"' $6
  IfErrors launchFailed
  System::Call 'kernel32::CloseHandle(p r3)'
  Delete "$5"
  SetErrorLevel $6
  Quit

  launchFailed:
  System::Call 'kernel32::CloseHandle(p r3)'
  MessageBox MB_RETRYCANCEL|MB_ICONSTOP "Nova Setup could not open. Retry to verify and open it again, or cancel and use the offline installer." /SD IDCANCEL IDRETRY verify
  cancelled:
  Delete "$5"
  SetErrorLevel 1
  Quit
SectionEnd
