# download_geoip.ps1 — Downloads MaxMind GeoLite2-City database.
#
# Prerequisites:
#   - Free MaxMind account (https://www.maxmind.com/en/geolite2/signup)
#   - License key set as environment variable: MAXMIND_LICENSE_KEY
#     OR pass via -LicenseKey parameter
#
# Run from listener/ dir:
#   .\scripts\download_geoip.ps1
#   .\scripts\download_geoip.ps1 -LicenseKey "your_key_here"

param(
    [string]$LicenseKey = $env:MAXMIND_LICENSE_KEY
)

if (-not $LicenseKey) {
    Write-Host "ERROR: No license key provided." -ForegroundColor Red
    Write-Host "Set env var MAXMIND_LICENSE_KEY or pass -LicenseKey 'xxx'" -ForegroundColor Yellow
    Write-Host "Sign up free: https://www.maxmind.com/en/geolite2/signup" -ForegroundColor Yellow
    exit 1
}

$DataDir = Join-Path $PSScriptRoot ".." "data"
if (-not (Test-Path $DataDir)) {
    New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
}

$Url = "https://download.maxmind.com/app/geoip_download?edition_id=GeoLite2-City&license_key=$LicenseKey&suffix=tar.gz"
$TarPath = Join-Path $DataDir "geolite2-city.tar.gz"
$ExtractDir = Join-Path $DataDir "geolite2-extract"

Write-Host "Downloading GeoLite2-City..." -ForegroundColor Cyan
Invoke-WebRequest -Uri $Url -OutFile $TarPath -UseBasicParsing

# Extract — Windows 10+ has tar built-in
Write-Host "Extracting..." -ForegroundColor Cyan
if (Test-Path $ExtractDir) { Remove-Item -Recurse -Force $ExtractDir }
New-Item -ItemType Directory -Path $ExtractDir -Force | Out-Null
tar -xzf $TarPath -C $ExtractDir

# Find the .mmdb file (it lives in a dated subfolder) and move to expected path
$Mmdb = Get-ChildItem -Path $ExtractDir -Filter "*.mmdb" -Recurse | Select-Object -First 1
if (-not $Mmdb) {
    Write-Host "ERROR: .mmdb file not found in extract" -ForegroundColor Red
    exit 1
}

$TargetPath = Join-Path $DataDir "geolite2-city.mmdb"
Move-Item -Path $Mmdb.FullName -Destination $TargetPath -Force

# Cleanup
Remove-Item -Path $TarPath -Force
Remove-Item -Path $ExtractDir -Recurse -Force

Write-Host "Done. Database at: $TargetPath" -ForegroundColor Green
Write-Host "File size: $([math]::Round((Get-Item $TargetPath).Length / 1MB, 1)) MB" -ForegroundColor Cyan
