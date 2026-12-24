!macro NSIS_HOOK_PREUNINSTALL
  ; The OCR engine pack and the standalone UniDoc pack are downloaded after
  ; installation into user data. Remove both with the app so uninstall does not
  ; leave ~2 GB + ~41 MB behind.
  RMDir /r "$LOCALAPPDATA\PdfToAll\engines"
  RMDir /r "$LOCALAPPDATA\PdfToAll\unidoc"
!macroend
