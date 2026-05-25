# setup_geth.ps1 — Boots geth-sepolia in snap-sync mode with admin + txpool RPC.
#
# Prerequisites:
#   - geth installed (choco install geth, OR direct download from geth.ethereum.org)
#   - C:\Users\benmi\Documents\media-auth\geth-data dir created
#   - 150GB+ free disk space
#   - Windows Firewall allows geth.exe outbound (devp2p needs port 30303)
#
# Run from elevated PowerShell, in dedicated window (leave open during sync):
#   .\setup_geth.ps1
#
# Sync runs 6-8 hours wall-clock. Watch for "Imported new chain segment" lines
# and a counter that ticks up to current Sepolia head.

$DataDir = "C:\Users\benmi\Documents\media-auth\geth-data"

# Ensure data dir exists
if (-not (Test-Path $DataDir)) {
    New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
    Write-Host "Created data dir: $DataDir" -ForegroundColor Green
}

# Verify geth is on PATH
try {
    $version = (geth version 2>$null) -join "`n"
    Write-Host "Geth detected:" -ForegroundColor Green
    Write-Host $version
} catch {
    Write-Host "ERROR: geth not found on PATH." -ForegroundColor Red
    Write-Host "Install via: choco install geth (elevated)" -ForegroundColor Yellow
    Write-Host "Or download: https://geth.ethereum.org/downloads" -ForegroundColor Yellow
    exit 1
}

# Disk space sanity check
$freeBytes = (Get-PSDrive C).Free
$freeGB = [math]::Round($freeBytes / 1GB, 1)
Write-Host "C: drive free: $freeGB GB" -ForegroundColor Cyan
if ($freeGB -lt 160) {
    Write-Host "WARNING: <160 GB free. Sepolia snap-sync needs ~150 GB." -ForegroundColor Yellow
    $resp = Read-Host "Continue anyway? (y/N)"
    if ($resp -ne "y" -and $resp -ne "Y") { exit 0 }
}

Write-Host ""
Write-Host "Starting geth Sepolia snap-sync. Leave this window OPEN." -ForegroundColor Cyan
Write-Host "Sync ETA: 6-8 hours. Press Ctrl+C to stop." -ForegroundColor Cyan
Write-Host ""

# Start geth with the config the listener expects
geth `
  --sepolia `
  --datadir $DataDir `
  --syncmode snap `
  --http `
  --http.addr 127.0.0.1 `
  --http.port 8545 `
  --http.api eth,net,web3,admin,txpool `
  --ws `
  --ws.addr 127.0.0.1 `
  --ws.port 8546 `
  --ws.api eth,net,web3,admin,txpool `
  --maxpeers 50 `
  --cache 4096
