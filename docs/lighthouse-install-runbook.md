# Prysm + Geth-Sepolia — Install + Wire-Up Runbook

**Created 2026-05-18 evening session. Pivoted Prysm → Prysm same session because Prysm v8.x no longer ships Windows binaries.** Unblocks the stalled Geth Sepolia sync. Post-Merge, Geth (execution client) requires a consensus client to feed it chain heads via the Engine API on port 8551. Without one, Geth sits idle. This runbook installs Prysm (which ships an official Windows binary), wires the JWT auth between Geth and Prysm, restarts Geth with the right flags, and starts both syncing.

**Target time:** 25–35 min hands-on. Then walk away — both clients sync overnight.

**Power-management note (read FIRST):** if your laptop sleeps during sync, both clients stall and the sync restarts at reconnect. Before starting, open Windows Settings → System → Power → Screen and sleep → set "When plugged in, put my device to sleep after" to **Never**. Set the screen-off timer to whatever you like. Plug in the laptop and leave it plugged in tonight.

---

## STEP 1 — Stop current Geth (~30 sec)

In whichever PowerShell window has Geth running, press `Ctrl+C`. Wait for "INFO Blockchain stopped" or similar. Close the window.

If you don't see a Geth window, no harm — skip ahead.

---

## STEP 2 — Generate JWT secret (~30 sec)

Both clients must share a 32-byte hex secret to authenticate the Engine API channel. Open a new PowerShell window and run:

```powershell
$jwtPath = "C:\Users\benmi\Documents\media-auth\jwt.hex"
$bytes = New-Object byte[] 32
[System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
[BitConverter]::ToString($bytes).Replace("-","").ToLower() | Out-File -NoNewline -Encoding ASCII $jwtPath
Get-Content $jwtPath
```

You should see a 64-character hex string echoed. The file `C:\Users\benmi\Documents\media-auth\jwt.hex` now exists. Both clients will read it.

**Verify:** `Test-Path C:\Users\benmi\Documents\media-auth\jwt.hex` should return `True`.

---

## STEP 3 — Download + install Prysm (~5–10 min)

Prysm ships pre-built Windows binaries.

1. Go to https://github.com/prysmaticlabs/prysm/releases/latest
2. Scroll to the Assets section.
3. Download **`beacon-chain-vX.X.X-windows-amd64.exe`** — that single .exe is the whole beacon-node binary.
4. (Optional but recommended) Also download the matching `beacon-chain-vX.X.X-windows-amd64.exe.sha256` so you can verify the checksum if you want.
5. Save the .exe to `C:\Users\benmi\Documents\media-auth\prysm\` (create that folder first).

```powershell
mkdir C:\Users\benmi\Documents\media-auth\prysm -ErrorAction SilentlyContinue
# After downloading, rename the binary to a stable name:
Move-Item "C:\Users\benmi\Downloads\beacon-chain-v*-windows-amd64.exe" `
          "C:\Users\benmi\Documents\media-auth\prysm\beacon-chain.exe"
```

6. Verify:

```powershell
C:\Users\benmi\Documents\media-auth\prysm\beacon-chain.exe --version
```

You should see `prysm/version: ...` output.

**Note on Windows SmartScreen:** the first time you run an unsigned binary, Windows may pop up "Windows protected your PC." Click "More info" → "Run anyway." Prysm is a well-known reputable project; this is just Windows being cautious about new binaries.

---

## STEP 4 — Restart Geth with Engine API enabled (~2 min)

The Geth command needs `--authrpc.*` flags now. Open a new PowerShell window (call this **the Geth window**) and run:

```powershell
cd C:\Users\benmi\Documents\media-auth

geth `
  --sepolia `
  --datadir C:\Users\benmi\Documents\media-auth\geth-data `
  --syncmode snap `
  --http `
  --http.addr 127.0.0.1 `
  --http.port 8545 `
  --http.api eth,net,web3,admin,txpool `
  --ws `
  --ws.addr 127.0.0.1 `
  --ws.port 8546 `
  --ws.api eth,net,web3,admin,txpool `
  --authrpc.addr 127.0.0.1 `
  --authrpc.port 8551 `
  --authrpc.vhosts localhost `
  --authrpc.jwtsecret C:\Users\benmi\Documents\media-auth\jwt.hex `
  --maxpeers 50 `
  --cache 4096
```

**What you're looking for:** log lines like `Started P2P networking`, `Loaded most recent local block`, and (importantly) `Engine API listening on 127.0.0.1:8551`. Leave this window open.

If Geth complains about an existing chain-data version mismatch, you may need to wipe `geth-data` and re-snap from zero — verify whether that's needed by reading the error before deleting anything.

---

## STEP 5 — Start Prysm with checkpoint sync (~2 min hands-on, then it runs)

In a third PowerShell window (the Prysm window):

```powershell
cd C:\Users\benmi\Documents\media-auth

.\prysm\beacon-chain.exe `
  --sepolia `
  --datadir=C:\Users\benmi\Documents\media-auth\prysm-data `
  --execution-endpoint=http://127.0.0.1:8551 `
  --jwt-secret=C:\Users\benmi\Documents\media-auth\jwt.hex `
  --checkpoint-sync-url=https://sepolia.beaconstate.info `
  --genesis-beacon-api-url=https://sepolia.beaconstate.info `
  --rpc-host=127.0.0.1 `
  --rpc-port=4000 `
  --grpc-gateway-host=127.0.0.1 `
  --grpc-gateway-port=3500 `
  --accept-terms-of-use
```

**`--checkpoint-sync-url` is the magic line.** Instead of syncing the Beacon chain from genesis (which would take days on Sepolia), Prysm pulls a recent finalized checkpoint and starts from there. Sync completes in minutes-to-an-hour, not days. `--genesis-beacon-api-url` lets Prysm fetch the genesis state from the same trusted source.

**What you're looking for:**

1. Within ~30 sec: log lines about loading the checkpoint state and backfilling — checkpoint sync working.
2. Within ~1 min: log lines about connecting to the execution endpoint — Prysm found Geth.
3. Within ~2 min: `connected to execution client` (or similar) — JWT auth worked, the two are talking.

If you see auth failures: the JWT file must be exactly the same on both sides. Re-check Step 2 produced the file correctly. Most common gotcha: the file has a trailing newline that Prysm or Geth doesn't tolerate. The Step 2 command uses `-NoNewline` to avoid this; if you ran something different, regenerate.

---

## STEP 6 — Verify both clients are healthy (~3 min)

In a fourth PowerShell window:

```powershell
# Geth sync status
$gethSync = (Invoke-RestMethod -Uri http://127.0.0.1:8545 -Method POST -ContentType "application/json" -Body '{"jsonrpc":"2.0","method":"eth_syncing","params":[],"id":1}')
$gethSync.result

# Prysm sync status
Invoke-RestMethod -Uri http://127.0.0.1:3500/eth/v1/node/syncing
```

**Geth `eth_syncing`** returns either `false` (not syncing — usually means done OR not started) or an object with `currentBlock`, `highestBlock`, etc. (actively syncing). Snap-sync shows progress as `currentBlock` climbs toward `highestBlock`.

**Prysm `/node/syncing`** returns JSON like:
```json
{"data":{"head_slot":"...","sync_distance":"123","is_syncing":true,"is_optimistic":false,"el_offline":false}}
```
`sync_distance` should decrease over time. `el_offline: false` means Prysm can talk to Geth.

---

## STEP 7 — Walk away (~0 min)

Both clients now sync in their windows. Prysm hits chain tip in ~30 min via checkpoint sync. Geth snap-sync is the slow one — anywhere from a couple of hours to overnight on Sepolia depending on peer quality. Tomorrow morning both should be in sync.

Don't close the windows. Don't let the laptop sleep. Leave it plugged in. Lights on the LED — Geth is doing tens of MB/s of disk I/O while syncing, which is normal.

---

## STEP 8 — Tomorrow morning sanity check

Re-run the Step 6 commands. Both should show:

- Geth `eth_syncing` returns `false` (means sync finished)
- Prysm `sync_distance` is `0` and `is_syncing` is `false`

If yes → S3 smoke-test is unblocked. Go run the existing media-auth test scripts against the synced node.

If no after 24 hours → something's wrong. Most common: peer-discovery failure (firewall blocking inbound 30303/UDP), or laptop slept overnight. Triage from Prysm + Geth logs.

---

## Troubleshooting cheat sheet

| Symptom | Likely cause | Fix |
|---|---|---|
| `auth: bad JWT` | JWT file mismatched | Re-run Step 2; restart both clients |
| `Engine API connection established` never appears | Geth not running with `--authrpc.*` flags, or port 8551 blocked | Verify Geth flags; check firewall |
| Prysm `el_offline: true` | Geth crashed or not reachable | Look at Geth window for errors |
| Geth sync stuck at low block | Few peers | Wait; `admin.peerCount` over RPC; if < 5 after an hour, restart Geth |
| Laptop slept | Prysm + Geth both stall, sync restarts on wake | Power settings → never sleep when plugged in |
| Sync takes longer than 24 hours | Disk slow, or peer-quality poor | Switch to SSD for `geth-data` if HDD; or move to Hetzner cloud node |

---

## What this unblocks

Per the Media Auth project's `prototype-scope-v1.md` S3 + S4 work — local Sepolia node enables:

- Real broadcast → real on-chain transaction
- Real listener event subscription
- The geo-IP experiment series (A through D in `experiments-log.md`)
- All Phase 1 experiments that were blocked on having a synced node

If sync fails repeatedly tonight, the fallback is a Hetzner-hosted node. We can scope that as a separate task — but it's a bigger lift than tonight's 30 min.
