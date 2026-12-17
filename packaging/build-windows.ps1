# Build the frozen Windows executable and zip it.
#
#   pwsh packaging/build-windows.ps1 -Version 0.1.1
#   pwsh packaging/build-windows.ps1 -Version 0.1.1 -OutputRoot "$env:TEMP\pdftoall-build"
#
# Requires: pyinstaller (pip), Python 3.12 x64 on PATH.
param(
    [string]$Version = "0.1.1",
    [string]$Arch = "x64",
    [string]$OutputRoot = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root
if (-not $OutputRoot) { $OutputRoot = $root }
$OutputRoot = (Resolve-Path -LiteralPath (New-Item -ItemType Directory -Force -Path $OutputRoot)).Path
$buildDir = Join-Path $OutputRoot "build"
$distDir = Join-Path $OutputRoot "dist"
$workDir = Join-Path $buildDir "pyinstaller"
$packageDir = Join-Path $distDir "packages"
$exe = Join-Path $distDir "pdftoall/pdftoall.exe"

Write-Host "== version $Version, $Arch =="
# PyInstaller follows imports into optional neural engines if they happen to be
# installed in the build venv, pulling torch/transformers (GBs) into the binary.
$heavy = (python -c "import importlib.util as u; print(', '.join(m for m in ('torch', 'docling', 'marker', 'transformers') if u.find_spec(m)))").Trim()
if ($heavy) { throw "build environment has optional neural packages ($heavy); use a clean venv with only runtime deps + pyinstaller" }
Remove-Item -Recurse -Force $workDir, $distDir -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $workDir, $packageDir | Out-Null

# --collect-all is required for the .pptx/.docx templates and pdfminer cmaps:
# without them the build succeeds and the program fails at runtime.
python -m PyInstaller `
    --noconfirm --clean --onedir --console `
    --name pdftoall `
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
    --distpath $distDir --workpath $workDir --specpath $workDir `
    packaging/pyinstaller_entry.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

Write-Host "== smoke test =="
$versionText = & $exe --version
if ($LASTEXITCODE -ne 0) { throw "frozen binary does not start" }
if ($versionText -notmatch [regex]::Escape($Version)) {
    throw "frozen binary version mismatch: got '$versionText', expected $Version"
}
Write-Host $versionText
& $exe info samples/quarterly-review.pdf
if ($LASTEXITCODE -ne 0) { throw "frozen binary cannot parse a PDF" }

$smoke = Join-Path $buildDir "smoke"
Remove-Item -Recurse -Force $smoke -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $smoke | Out-Null
& $exe convert samples/quarterly-review.pdf -o $smoke
if ($LASTEXITCODE -ne 0) { throw "frozen binary cannot convert a PDF" }
foreach ($fmt in @("docx", "pptx", "xlsx")) {
    $produced = Join-Path $smoke "quarterly-review.$fmt"
    if (-not (Test-Path $produced) -or (Get-Item $produced).Length -lt 1000) {
        throw "smoke conversion did not produce $fmt"
    }
}
Write-Host "smoke conversion ok (docx, pptx, xlsx)"

Write-Host "== API smoke test =="
$servePort = 18765
$serve = Start-Process -FilePath $exe -ArgumentList @("serve", "--port", "$servePort") -PassThru -WindowStyle Hidden
try {
    $healthy = $false
    for ($attempt = 0; $attempt -lt 40; $attempt++) {
        try {
            $health = Invoke-RestMethod -Uri "http://127.0.0.1:$servePort/health" -TimeoutSec 1
            if ($health.status -eq "ok") { $healthy = $true; break }
        } catch { }
        Start-Sleep -Milliseconds 250
    }
    if (-not $healthy) { throw "frozen API server did not answer /health on port $servePort" }
} finally {
    if ($serve -and -not $serve.HasExited) { Stop-Process -Id $serve.Id -Force -ErrorAction SilentlyContinue }
}
Write-Host "API smoke ok (pdftoall serve -> /health)"

Copy-Item (Join-Path $root "packaging/WINDOWS-README.txt") (Join-Path $distDir "pdftoall/README.txt")
Copy-Item (Join-Path $root "LICENSE") (Join-Path $distDir "pdftoall/LICENSE")
& python (Join-Path $root "packaging/collect_licenses.py") --output (Join-Path $distDir "pdftoall/THIRD_PARTY_LICENSES.txt")
if ($LASTEXITCODE -ne 0) { throw "license collection failed" }

Write-Host "== archive =="
$zip = Join-Path $packageDir "pdftoall-$Version-windows-$Arch.zip"
Compress-Archive -Path (Join-Path $distDir "pdftoall") -DestinationPath $zip -Force
Get-ChildItem $packageDir | Format-Table Name, Length
