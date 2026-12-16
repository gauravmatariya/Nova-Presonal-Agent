; Keep the original assisted Nova installer and its per-user directory.
; Installer scope is independent of the authenticated Nova account role.
!ifndef BUILD_UNINSTALLER
  !macro customInstallMode
    StrCpy $isForceCurrentInstall "1"
  !macroend
  !macro customInit
    !insertmacro setInstallModePerUser
    StrCpy $hasPerMachineInstallation "0"
    StrCpy $hasPerUserInstallation "1"
  !macroend
!endif
