# mock/ — Hardhat-local Listener Harness

Development scaffold so we can build and test the listener pipeline without a synced geth-sepolia node. Crucial X9 SSD is in transit; this lets us proceed in the meantime.

**What this proves:** the listener plumbing — JSON-RPC subscription, calldata magic detection, bundle parsing, ed25519 signature verification, chain timestamp lookup — all works end-to-end against a local node.

**What this does NOT prove:** the geography signal. Hardhat has no peer mesh, so `listener/peers.py` and `listener/geoip.py` are not exercised here. That validation requires Sepolia + two listeners, post-SSD.

---

## Architecture: reuse, not throwaway

The mock runs THE SAME listener modules that will run against Sepolia. Only the connection factory call differs:

```python
# Today (mock)
async with GethConnection.from_websocket("ws://127.0.0.1:8545") as conn:
    ...

# Post-SSD (production)
async with GethConnection.from_ipc(r"C:\Users\benmi\Documents\media-auth\geth-data\geth.ipc") as conn:
    ...
```

When the SSD arrives, `mock/listen.py` is replaced by `listener/listener/main.py` with one URL change and we add the geography modules. No rewrite.

---

## One-time setup

### 1. Listener (Python)

```powershell
cd C:\Users\benmi\Documents\media-auth\listener
pip install -e .
```

This installs `web3>=7`, `cryptography`, `fastapi`, etc., and makes `listener.node`, `listener.filter`, `listener.verify` importable.

### 2. Mock harness (Node)

```powershell
cd C:\Users\benmi\Documents\media-auth\mock
npm install
```

Pulls hardhat, viem, @noble/ed25519, @noble/hashes.

---

## Run loop — three terminals

### Terminal 1 — hardhat node

```powershell
cd C:\Users\benmi\Documents\media-auth\mock
npx hardhat node
```

Boots a local JSON-RPC node at `http://127.0.0.1:8545` (HTTP and WebSocket on the same port). Prints 20 prefunded accounts; we use account #0 for broadcasts. Leave running.

### Terminal 2 — listener

```powershell
cd C:\Users\benmi\Documents\media-auth\mock
python listen.py
```

Connects to the WebSocket, subscribes to pending transactions, prints structured output for any tx whose calldata starts with `0x4d454441` (MEDA). Leave running.

### Terminal 3 — broadcast

```powershell
cd C:\Users\benmi\Documents\media-auth\mock

# Test the magic + parse path with a deliberately invalid signature
node broadcast-fake.mjs

# Test the full path including ed25519 verification
node broadcast-signed.mjs
```

---

## Expected output

In Terminal 2, after running `node broadcast-signed.mjs`:

```
[listen] media-auth tx #1
  tx_hash:           0x...
  from:              0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266
  content_hash:      0x...
  public_key:        0x...
  signature[:16]:    0x...
  L1 signature_valid: true
  L2 block_number:    1
  L2 block_timestamp: 1747...
```

After `node broadcast-fake.mjs`, the same shape but `L1 signature_valid: false`.

If you see neither, hardhat may not be exposing WebSocket on port 8545 — confirm with `curl http://127.0.0.1:8545` returns a JSON-RPC error (rather than connection refused), and check that listen.py's `HARDHAT_WS_URL` matches.

---

## Mapping mock → production

| Mock (today) | Production (post-SSD) |
|---|---|
| `mock/listen.py` (thin runner) | `listener/listener/main.py` (full runner) |
| `GethConnection.from_websocket("ws://127.0.0.1:8545")` | `GethConnection.from_ipc(r"...\geth.ipc")` |
| `mock/broadcast-*.mjs` (Node + viem) | `client/src/chain.ts` (browser + viem) |
| Hardhat auto-mining (sub-second blocks) | Sepolia ~12s blocks |
| No peer mesh — peers.py/geoip.py untested | Real peer mesh — geography signal becomes measurable |
| One node, one vantage | Two listeners (Ben laptop + Hetzner Frankfurt VPS) |

---

## Troubleshooting

- **"could not connect to ws://127.0.0.1:8545"** — hardhat node isn't running, or it's on a different port. Check Terminal 1.
- **"unexpected chain_id"** — listen.py's allow-list expects 31337 (hardhat) or 11155111 (Sepolia). If you customized hardhat's chainId, update `ALLOWED_CHAIN_IDS` in `listener/listener/node.py`.
- **`ModuleNotFoundError: listener`** — you skipped the `pip install -e .` step in `listener/`. The fallback sys.path injection in listen.py only works if the project tree is intact relative to the file.
- **Hardhat WS handshake fails** — older hardhat versions (<2.20) had buggy WS. Upgrade with `npm install --save-dev hardhat@latest`.
- **`InvalidSignature` is silent in verify.py** — by design. `verify_capture_signature` returns False rather than raising, so the listener never crashes on a malformed bundle.

---

## What to check when SSD arrives

1. Same `listen.py` shape works against geth-sepolia by switching the factory call.
2. `get_peers()` returns a non-empty list (geth admin namespace).
3. Pending-tx dwell time becomes meaningful (Sepolia ~seconds before inclusion vs hardhat sub-millisecond) — this is what lets `peers.py` measure first-hop arrival timing in S9.
