# Tonight's Session Plan — Media Auth Phase 1 Kickoff

**Goal:** start the geth-sepolia snap-sync (background 6-8 hrs), get repo to a state where you can resume Saturday morning against a synced node.

---

## STEP 0 — Pre-S1 prep (~15 min)

Three accounts to create. Free, fast.

1. **Alchemy account** — for Sepolia faucet + RPC fallback for Experiment D later.
   → https://www.alchemy.com → sign up free → create app, network = Sepolia → save the API key
2. **MaxMind GeoLite2 license key** — for the listener's geo-IP database.
   → https://www.maxmind.com/en/geolite2/signup → request free license key → confirm email → save license key
3. **GitHub repo** — `media-auth`, **private** for Phase 1.
   → https://github.com/new → private repo → don't initialize with README (we have ours)

**Save:** Alchemy API key, MaxMind license key, GitHub repo URL. You'll paste them into `.env` later.

---

## STEP 1 — Start geth-sepolia sync IMMEDIATELY (~10 min to start, 6-8 hrs to complete)

This is the critical-path move. Start it FIRST so it runs while you do everything else.

```powershell
# Install geth via Chocolatey (run in elevated PowerShell — "Run as administrator")
choco install geth

# Verify install
geth version

# Create data directory + start snap-sync against Sepolia
mkdir C:\Users\benmi\Documents\media-auth\geth-data
cd C:\Users\benmi\Documents\media-auth

# Boot geth-sepolia in snap-sync mode + IPC + admin/txpool RPC enabled
# Run this in a dedicated PowerShell window — leave it open overnight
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
  --maxpeers 50 `
  --cache 4096
```

**What you're looking for:** log lines like `Imported new chain segment ...` and `Looking for peers`. The sync will say it's at block X of Y; let it run.

**Don't have Chocolatey?** Direct download:
- https://geth.ethereum.org/downloads → Geth & Tools 1.14.x → Windows 64-bit zip
- Extract, add to PATH, then run the same `geth --sepolia ...` command

**Disk space check:** Sepolia snap-sync is ~150 GB. Verify you have it.
```powershell
Get-PSDrive C | Select-Object Used, Free
```

---

## STEP 2 — Repo init while geth syncs (~30 min)

In a SEPARATE PowerShell window (geth keeps running in the first):

```powershell
cd C:\Users\benmi\Documents\media-auth

# Init git
git init
git branch -M main

# Stage what we have
git add README.md .gitignore docs/
git commit -m "Phase 1 kickoff — repo skeleton, threat model, design docs"

# Connect to GitHub (replace with your URL from STEP 0)
git remote add origin https://github.com/YOUR_USERNAME/media-auth.git
git push -u origin main
```

Verify it lands. You should see your README, .gitignore, and docs/ on GitHub.

---

## STEP 3 — Sourdough starter feed (~5 min, around 8 PM)

**Don't skip this.** If you skip the Friday feed, the whole sourdough sequence shifts a day.

- 50g starter + 50g flour + 50g water (1:1:1 ratio)
- Mix in a clean jar, mark the level with a rubber band
- Leave on counter overnight
- Check at bedtime — if not bubbling, leave; if doubled, refrigerate to slow it down so it's ready Saturday AM

---

## STEP 4 (optional, if you have evening energy) — S3 from spec: smoke-test tx

Once geth has at least started syncing (doesn't need to be DONE — just running and accepting RPC), you can do S3:

1. Generate a burner secp256k1 wallet (any tool — `viem`, `ethers`, even MyEtherWallet offline)
2. Fund it via Alchemy Sepolia faucet (1 ETH/day)
3. Send a smoke-test self-transfer through your local geth's HTTP RPC at localhost:8545

**Defer if you're tired.** This is a 90-min step; doing it tomorrow against a fully-synced node is cleaner.

---

## STEP 5 — Stop, sleep, resume Saturday

Leave the geth window OPEN overnight. Sync will complete in the night.

Saturday morning checklist:
1. Check geth log — confirm sync is at "synced" or near-current block
2. Read `prototype-scope-v1.md` §1 file tree + §2 function signatures while drinking coffee
3. Begin S4 (client `crypto.ts`)
4. Around 8 AM: mix sourdough dough (per planning-v0.1's sourdough section in your MTL)

---

## What we're explicitly NOT doing tonight

- Hetzner VPS setup (S14) — Saturday or Sunday
- Listener service (S7-S12) — Saturday
- Capture client (S4-S6) — Saturday
- Any Phase 2 work

Constraint: tonight is about NOT blocking Saturday. The geth sync is the only critical-path item; everything else can shift.

---

## Help-me-stuck triggers

If anything fails:
1. **`choco install geth` fails** — try direct download or use `winget install go-ethereum.geth`
2. **geth refuses to start** — check disk space (need 150GB+), check port 8545/8546 not already in use
3. **Sync stalls at 0 peers** — Windows Firewall may be blocking. Allow geth.exe through firewall
4. **GitHub push fails** — check git config user.name + user.email are set

Ping me with the exact error.
