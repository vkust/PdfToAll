PdfToAll — PDF & images to DOCX / XLSX / PPTX / Markdown, offline
===============================================================

Portable build: nothing to install, nothing is written outside the folder
except the files you ask for.

Quick start
-----------
  pdftoall.exe convert report.pdf -o out
  pdftoall.exe convert photo.png scan.jpg -o out
  pdftoall.exe convert report.pdf -f xlsx
  pdftoall.exe convert report.pdf -f md
  pdftoall.exe convert a.pdf b.pdf folder\ -o out --progress
  pdftoall.exe info report.pdf
  pdftoall.exe serve --port 8765
  pdftoall.exe --help

"serve" starts the local API used by the PdfToAll desktop shell
(http://127.0.0.1:8765); keep it running while the shell is open.

Third-party license texts are in THIRD_PARTY_LICENSES.txt next to this file;
the project itself is MIT (see LICENSE).

Windows SmartScreen may warn about an unsigned executable: the build is not
code-signed yet. "More info" -> "Run anyway", or build from source.

Everything runs locally: no network access, no uploads, no telemetry.

Source and issues: https://github.com/vkust/PdfToAll
