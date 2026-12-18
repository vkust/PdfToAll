# Build the one-file API sidecar for the Tauri desktop installer.
#
#   pwsh packaging/build-sidecar.ps1 -Triple x86_64-pc-windows-msvc
#   powershell -File packaging/build-sidecar.ps1 -Triple x86_64-pc-windows-gnu
#
# Requires: pyinstaller, and the project installed with the `api` extra
# (`python -m pip install -e ".[api]"`). The output name carries the Rust target
# triple so Tauri's `bundle.externalBin` picks it up during `tauri build`.
param(
    [string]$Triple = "",
    [string]$OutputRoot = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root
if (-not $Triple) {
    $rustc = Get-Command rustc -ErrorAction Stop
    $Triple = (& $rustc.Source -vV | Select-String '^host:' | ForEach-Object { $_.Line.Split(':')[1].Trim() })
}
if ($OutputRoot) {
    $outDir = $OutputRoot
} else {
    $outDir = Join-Path $root "desktop/src-tauri/binaries"
}
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

$work = Join-Path ([System.IO.Path]::GetTempPath()) "pdftoall-sidecar-build"
$dist = Join-Path $work "dist"
Remove-Item -Recurse -Force $work -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $work | Out-Null

Write-Host "== sidecar version $((& python -c 'import pdftoall; print(pdftoall.__version__)')) triple $Triple =="
# One-file executable so Tauri can ship a single externalBin; collect API deps
# explicitly (uvicorn's dynamic protocol/loop imports are not always detected).
python -m PyInstaller `
    --noconfirm --clean --onefile --console `
    --name pdftoall-api `
    --paths src `
    --collect-all pdfplumber `
    --collect-all pdfminer `
    --collect-all pptx `
    --collect-all docx `
    --collect-all openpyxl `
    --collect-all fastapi `
    --collect-all starlette `
    --collect-all uvicorn `
    --collect-all pydantic `
    --hidden-import pdftoall.api `
    --distpath $dist --workpath (Join-Path $work "pyinstaller") --specpath (Join-Path $work "pyinstaller") `
    packaging/pyinstaller_entry.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller sidecar build failed" }

$exe = Join-Path $dist "pdftoall-api.exe"
if (-not (Test-Path $exe)) { throw "sidecar executable was not produced at $exe" }
$target = Join-Path $outDir "pdftoall-api-$Triple.exe"
Copy-Item $exe $target -Force
& $target --version
if ($LASTEXITCODE -ne 0) { throw "sidecar does not start" }
Write-Host "wrote $target ($((Get-Item $target).Length) bytes)"
