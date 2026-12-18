!macro NSIS_HOOK_PREUNINSTALL
  ; The OCR engine pack is downloaded after installation into user data.
  ; Remove it together with the app so uninstall does not leave ~2 GB behind.
  RMDir /r "$LOCALAPPDATA\PdfToAll\engines"
!macroend
