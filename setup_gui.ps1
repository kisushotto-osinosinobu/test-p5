param([string]$Python = "")
$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath ".venv\Scripts\python.exe")) {
    if ($Python) {
        & $Python -m venv .venv
    } else {
        py -3.12 -m venv .venv
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Cannot create Python environment. Use -Python with a Python 3.12 x64 executable."
    }
}
& .\.venv\Scripts\python.exe -m pip install -r requirements-gui.txt ruff jsonschema
if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }

& (Join-Path $PSScriptRoot "tools/setup_ocr.ps1")
Write-Host "Ready. Double-click FtbP5X-MAA.exe or start_gui.cmd to launch."
