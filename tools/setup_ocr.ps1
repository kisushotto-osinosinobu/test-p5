$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$model = Join-Path $root "assets/resource/model/ocr"
$expected = [ordered]@{
    "det.onnx" = "66C0F34CAAF432553710FD9973A7134D8CF924DB7109310C3D2562DCC39B209D"
    "rec.onnx" = "7DCF6298D77D2A6EB44C1EBEED990826CA895A9C68D955A3EACE00763D052949"
    "keys.txt" = "B5F2BFE2BDD9448429E3E82B51C789775D9B42F2403D082B00662EB77E401C5D"
}

function Test-Model([string]$Directory) {
    foreach ($name in $expected.Keys) {
        $file = Join-Path $Directory $name
        if (-not (Test-Path -LiteralPath $file -PathType Leaf) -or
            (Get-FileHash -LiteralPath $file).Hash -ne $expected[$name]) {
            return $false
        }
    }
    return $true
}

if (Test-Model $model) { return }

$upstream = Join-Path $root "assets/MaaCommonAssets/OCR/ppocr_v6/small"
if (Test-Model $upstream) {
    $source = $upstream
} else {
    $cache = Join-Path $root ".setup-cache"
    New-Item -ItemType Directory -Force -Path $cache | Out-Null
    $archive = Join-Path $cache "ppocr_v6-small.zip"
    $source = Join-Path $cache "ocr-$([guid]::NewGuid())"
    Write-Host "Downloading MaaCommonAssets OCR model..."
    if (Test-Path -LiteralPath $archive -PathType Leaf) {
        try {
            Expand-Archive -LiteralPath $archive -DestinationPath $source
        } catch {
            Write-Warning "Cached OCR archive could not be extracted."
        }
    }
    if (-not (Test-Model $source)) {
        Invoke-WebRequest -Uri "https://download.maafw.xyz/MaaCommonAssets/OCR/ppocr_v6/ppocr_v6-small.zip" -OutFile $archive -TimeoutSec 900
        Expand-Archive -LiteralPath $archive -DestinationPath $source -Force
    }
}

if (-not (Test-Model $source)) {
    throw "OCR model checksum mismatch. Required files: $($expected.Keys -join ', ')."
}
New-Item -ItemType Directory -Force -Path $model | Out-Null
foreach ($name in $expected.Keys) {
    Copy-Item -LiteralPath (Join-Path $source $name) -Destination $model -Force
}
