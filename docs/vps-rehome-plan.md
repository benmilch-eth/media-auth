# media-auth — node re-home plan (get geth off the laptop)

*Drafted 2026-05-23. Decision: the `geth-sepolia` node moves off Ben's laptop (236 GB drive, chronically full — a ~150 GB full node was never viable here, and it was the recurring cause of the Cowork VM failing to boot) onto a cloud VPS. This preserves the project's core geography signal AND gives the laptop durable headroom.*

## Why NOT hosted RPC (the thing we almost did)

Switching the publisher to Alchemy/Infura would **erase the entire experiment.** Per `docs/prototype-scope-v1.md` §0.2 + Experiment D: broadcasting through a public RPC means the listener measures the *RPC provider's* data center, not the publisher's location. The peer-geography signal — the whole point of media-auth — only exists when you broadcast through a **local gossip-participating geth node.** So the node is load-bearing; it just shouldn't live on this laptop.

## Target architecture

- **VPS (≥160 GB disk):** runs `geth-sepolia` (snap sync) **+ the Python listener, co-located.** The listener reaches geth over **local IPC** (`geth.ipc`) exactly as it does today (`node.py` `from_ipc`) — *no listener code change*. This is identical to the spec's "listener #2 on Hetzner Frankfurt" model.
- **Laptop:** runs ONLY the static `client/` + `verifier/` web apps (esbuild, tiny) and reaches the listener's FastAPI over the network. No node, no `chaindata`, no 150 GB.

This is also what `node.py` anticipated ("Lights up when the SSD arrives and geth-sepolia is synced") — the node was always meant to move off the laptop.

## Steps

1. **Provision a VPS** with ≥160 GB disk (Sepolia snap ~150 GB + headroom). ~€5–15/mo class.
2. **Install + sync geth** using the same flags as `listener/scripts/setup_geth.ps1` (Linux equivalent: `geth --sepolia --datadir /var/lib/geth --syncmode snap --http --http.addr 127.0.0.1 --http.api eth,net,web3,admin,txpool --ws --ws.addr 127.0.0.1 ...`). Keep geth bound to **127.0.0.1 on the VPS** — the listener uses IPC, so geth's RPC never needs to face the internet. Sync = 6–8 hrs.
3. **Run the listener on the VPS:** `LISTENER_MODE=sepolia GETH_IPC_PATH=/var/lib/geth/geth.ipc`. Expose its FastAPI **only** via SSH tunnel or authenticated endpoint — never open to the public internet.
4. **Laptop config change (the only client-side change):** point the `client/` + `verifier/` at the VPS listener's API URL instead of `localhost`. One env/config edit; I can make it precisely once the VPS endpoint exists.
5. **Security:** VPS firewall closed except SSH; geth RPC stays localhost-bound; listener API reached over tunnel/auth. (Even on testnet, never expose `admin`/`txpool` RPC publicly.)

## Decisions for Ben

- **VPS provider/region.** Spec wants a Frankfurt vantage; for a US vantage pick a US-East region. The region IS the location you're measuring, so choose deliberately.
- **One node now, or the two-listener setup** the spec ultimately wants (US + Frankfurt). Start with one to re-validate, add the second for the real two-vantage test.
- **Budget** for the VPS (~€5–15/mo).

## Local cleanup (do now, independent of the VPS work)

Delete `C:\Users\benmi\Documents\media-auth\geth-data` via **Shift+Delete** → frees ~31.5 GB. It's re-syncable Sepolia testnet data; no wallet keys live there (burner wallet is browser localStorage). Stop any running geth PowerShell window first (Ctrl+C) so the folder isn't locked.
