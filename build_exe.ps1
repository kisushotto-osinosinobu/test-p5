param(
    [string]$Python = "",
    [switch]$SkipRootCopy
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    & .\setup_gui.ps1 -Python $Python
}

& .\tools\setup_ocr.ps1
& ".\.venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean ".\FtbP5X-MAA.spec"
if ($LASTEXITCODE -ne 0) { throw "Desktop build failed ($LASTEXITCODE)." }

$package = Get-Item -LiteralPath ".\dist\FtbP5X-MAA.exe"
$version = $package.VersionInfo.ProductVersion
if ($version -notmatch '^\d+\.\d+\.\d+\+[a-f0-9]{12}(\.dirty)?$') {
    throw "The desktop executable has invalid version information."
}
$versioned = Join-Path $package.DirectoryName "FtbP5X-MAA-$version-win-x64.exe"
Copy-Item -LiteralPath $package.FullName -Destination $versioned -Force
if (-not $SkipRootCopy) {
    Copy-Item -LiteralPath $package.FullName -Destination ".\FtbP5X-MAA.exe" -Force
}
Write-Host "Created $versioned"
