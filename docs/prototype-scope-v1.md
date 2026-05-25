# Media Authenticity — Prototype Scope v1

**Author:** Ben Milch
**Date:** 2026-05-08
**Status:** Buildable Phase 1 spec. Replaces design-v0 §8.
**Predecessor:** `design-v0.md` (read first; this doc assumes it).

---

## 0. Pushback on v0 — what changed and why

Three things in v0 §8/§11 are load-bearing wrong. Fixing them before code is cheaper than discovering the geography signal is unfalsifiable mid-build.

### 0.1 Wrong chain (v0 §11.4)

v0 recommends **Optimism Sepolia**. Optimism is a single-sequencer rollup. Every transaction is sent to one centralized sequencer; there is no permissionless gossip mempool to measure. The "first-hop peer set" is undefined for L2s. Same problem on Arbitrum, Base, Polygon zkEVM, every modern rollup.

Solana is also wrong: the TPU is leader-based, transactions go directly to the current leader's UDP socket, not gossiped. The peer-geography signal only emerges in **devp2p-style gossip mempools**: Ethereum L1, Bitcoin, classic Ethereum, a handful of others.

**v1 picks: Ethereum Sepolia testnet (L1).** Real devp2p gossip. Free testnet ETH. Mature client tooling. The exact protocol behavior the project depends on is what Sepolia exhibits.

### 0.2 Web app → public RPC has no geography signal

v0's capture client is "single-page web app, submit signed bundle to testnet." If "submit" means `eth_sendRawTransaction` to Alchemy/Infura/Ankr — which is what every modern web wallet does — then **the broadcasting node's geography is the RPC provider's data center**. The publisher's location is invisible. The listener will measure Alchemy.

**v1 fixes this**: the prototype publisher must broadcast through a **locally-running geth-sepolia node** that participates in the gossip mempool. Phase 1 is not a deployable consumer product — it's a controlled experiment. Phase 2 figures out how a phone joins the gossip mesh (libp2p mobile, embedded light client, or relay through a known node — open research question).

### 0.3 One listener measures the listener, not the publisher

The first-hop peer set observed at any single node is dominated by **that node's own peer connections**. If Ben's listener has 50 peers and 3 of them are in NJ, those 3 will look like "the first hop" for any tx — including txs broadcast from Tehran. You cannot infer publisher geography from one vantage point without separating signal from listener bias.

**v1 fixes this** in two parts:
- **Two listeners at minimum** — one local (NJ), one remote (Hetzner Frankfurt VPS, ~$5/mo). Compare what each sees. If both converge on a centroid near the publisher across runs, the signal is real. If listener-1 reports NJ-centroid and listener-2 reports Frankfurt-centroid for the same tx, you've measured listener bias, not publisher.
- **Per-peer arrival-time vector**, not just "set of peers in 500ms window." Record (peer enode, ms-since-first-announcement) for every peer that re-announces the tx. Publisher position should be inferrable from the **shape** of that vector, not just its first element.

The two-listener requirement adds ~90 min to the build (S14). Cuttable if budget bites, but then the experiment doesn't conclusively answer the question — you'll have a result, but you won't be able to distinguish "real signal" from "Ben's cable modem topology."

### 0.4 Other v0 calls I'd weaken

- **"Witness" as project name** conflicts with witness.org, the leading citizen-journalism org you'll inevitably need to interop with or apply to for funding. Drop it. Better candidates not in v0's list: *Bystander*, *FirstHop*, *Earshot*, *Verisign* (taken, sadly), *Knownfrom*. Doesn't block Phase 1.
- **"Geographic attestation as headline value prop"** is weak. The honest headline is "verifiable timestamping for citizen-captured video, with a probabilistic geography check." Lead with timestamp + capture signature; geography is the differentiating but secondary check. Phase 1 still tests geography because that's the open question; the project's marketing leads with the parts you're sure of.
- **License — v0 leans Apache 2.0.** Lean **AGPL-3.0** for this specific project. The mission is "remain a public good"; copyleft prevents Truepic-style enterprise wrappers from forking, closing, and outcompeting the open version. Apache 2.0 maximizes adoption velocity but at the cost of mission drift you've explicitly named. AGPL is the honest match.
- **C2PA interop deferred to Phase 3.** Use C2PA-aligned primitives in Phase 1 even if you don't ship a full manifest: ed25519 + cose_sign1-style framing is what C2PA expects for the signature layer. Free Phase 3 prep.

Everything else in design-v0 stands.

---

## 1. File tree

```
media-auth/
├── README.md
├── LICENSE                            # AGPL-3.0 (see §6.6 — defer if repo stays private)
├── .gitignore
├── docs/
│   ├── design-v0.md                   # Original design (copy/symlink)
│   ├── prototype-scope-v1.md          # This document
│   ├── threat-model-phase1.md         # Honest list of what Phase 1 does/doesn't prove
│   └── experiments-log.md             # Live results, populated as runs happen
├── client/                            # Capture client SPA — TypeScript
│   ├── package.json
│   ├── tsconfig.json
│   ├── build.mjs                      # esbuild bundler script
│   ├── index.html                     # Single-page entry
│   └── src/
│       ├── main.ts                    # Bootstrap, wires DOM events to capture/broadcast
│       ├── crypto.ts                  # ed25519 keygen/sign + SHA-256 of file bytes
│       ├── capture.ts                 # File -> hash -> sign -> CaptureBundle
│       ├── chain.ts                   # Sepolia tx construction + raw broadcast
│       ├── encoding.ts                # Bundle <-> calldata layout (magic + version + fields)
│       ├── storage.ts                 # localStorage wrapper for device key + burner wallet
│       └── ui.ts                      # DOM helpers, no framework
├── verifier/                          # Verifier SPA — TypeScript, shares client/src/
│   ├── package.json
│   ├── index.html
│   └── src/
│       ├── main.ts                    # Tx-hash input -> fetch listener report -> render
│       ├── verify.ts                  # Re-verifies sig client-side, doesn't trust listener
│       └── render.ts                  # Layered verdict UI (L1/L2/L3 colored badges)
├── listener/                          # Listener service — Python 3.11
│   ├── pyproject.toml
│   ├── README.md
│   ├── listener/
│   │   ├── __init__.py
│   │   ├── main.py                    # Entry point: starts pending-tx watcher + API
│   │   ├── node.py                    # Web3.py IPC client to local geth-sepolia
│   │   ├── filter.py                  # is_media_auth_tx, parse_bundle
│   │   ├── peers.py                   # Per-tx (peer, arrival_time) ledger; cluster math
│   │   ├── geoip.py                   # MaxMind GeoLite2-City wrapper
│   │   ├── verify.py                  # ed25519 sig verify; chain timestamp lookup
│   │   ├── db.py                      # SQLite schema + writes
│   │   └── api.py                     # FastAPI: GET /report/{tx_hash}
│   ├── data/                          # gitignored; populated by setup script
│   │   └── geolite2-city.mmdb
│   └── scripts/
│       ├── setup_geth.sh              # Boots geth-sepolia w/ admin + txpool RPC enabled
│       ├── download_geoip.sh          # MaxMind download (requires free license key)
│       └── run_listener.sh            # systemd alternative for laptop/VPS run
├── tools/                             # Phase 1 measurement tooling (§5)
│   ├── measure_centroid_accuracy.py   # Reads experiments-log JSONL, computes haversine vs ground truth
│   ├── peer_dominance.py              # Detects the "fail" case: 3-5 peers dominate everywhere
│   ├── vpn_distinguishability.py      # Centroid delta on matched no-VPN/VPN run pairs
│   └── replay_from_pcap.py            # Optional: re-run analysis on captured tx data
└── infra/
    ├── vps-setup.md                   # Manual steps for Hetzner Frankfurt listener #2
    └── docker-compose.yml             # Optional: containerizes geth + listener
```

Notes on shape:
- `client/` and `verifier/` both compile to a single bundled JS file each. No vite, no React, no build step beyond `node build.mjs`.
- Verifier shares `crypto.ts` and `encoding.ts` with client via relative import to avoid double-implementation drift; shared code lives under `client/src/`, verifier imports it.
- `listener/data/` and `client/.env` are gitignored. The MaxMind license key and Sepolia RPC fallback URL go in `.env`.
- `tools/` are throwaway analysis scripts; don't over-engineer.

---

## 2. Function signatures

### Client (TypeScript)

```typescript
// client/src/crypto.ts
export interface DeviceKeypair {
  publicKey: Uint8Array;   // 32 bytes
  secretKey: Uint8Array;   // 64 bytes (ed25519 expanded)
}

export function generateOrLoadDeviceKey(): DeviceKeypair;
// Returns the device's ed25519 keypair from localStorage, generating a new one
// if absent. First use is irreversible: this key IS the device identity.

export async function sha256(bytes: Uint8Array): Promise<Uint8Array>;
// SubtleCrypto SHA-256. Streams via ReadableStream for files >50MB.

export function signContent(hash: Uint8Array, key: DeviceKeypair): Uint8Array;
// 64-byte ed25519 signature over the 32-byte content hash. Synchronous.

// client/src/capture.ts
export interface CaptureBundle {
  contentHash: Uint8Array;   // 32
  publicKey: Uint8Array;     // 32
  signature: Uint8Array;     // 64
  fileName: string;
  fileSize: number;
  capturedAtClient: number;  // unix ms, untrusted client clock
}

export async function captureFromFile(file: File, key: DeviceKeypair): Promise<CaptureBundle>;
// Streams file bytes through SHA-256 in 1MB chunks, signs the hash, returns the
// bundle. Does NOT upload the file in Phase 1 — only the bundle goes on-chain.

// client/src/encoding.ts
export const MAGIC = new Uint8Array([0x4D, 0x45, 0x44, 0x41]);  // "MEDA"
export const VERSION = 0x01;

export function encodeBundleAsCalldata(bundle: CaptureBundle): `0x${string}`;
// Layout: magic(4) || version(1) || hash(32) || pubkey(32) || sig(64) = 133 bytes.
// Returned as 0x-prefixed lowercase hex.

export function decodeBundleFromCalldata(hex: string): CaptureBundle | null;
// Inverse. Returns null if magic/version don't match or length is wrong.

// client/src/chain.ts
export interface BroadcastResult {
  txHash: `0x${string}`;
  rpcUrl: string;
  submittedAtClient: number;
}

export async function broadcastBundle(
  bundle: CaptureBundle,
  burnerKeyHex: string,
  rpcUrl: string,
): Promise<BroadcastResult>;
// Builds an EIP-1559 self-transfer (value=0, to=self) with the encoded bundle as
// calldata. Signs with burner secp256k1 key. Submits via eth_sendRawTransaction
// against rpcUrl (must be a local geth IPC-bridged HTTP endpoint, NOT a public
// RPC — see §0.2).

// client/src/storage.ts
export function getOrCreateBurnerWallet(): { privKeyHex: string; address: `0x${string}` };
// Generates and stores secp256k1 burner in localStorage on first use. WARNING:
// localStorage is not secure storage. Acceptable for Sepolia testnet ETH only.
```

### Listener (Python 3.11)

```python
# listener/listener/node.py
class GethConnection:
    """Web3.py IPC connection to local geth-sepolia. IPC (not HTTP) is required
    for newPendingTransactions subscription and for admin_peers polling."""

    def __init__(self, ipc_path: str = "/var/lib/geth/geth.ipc") -> None: ...

    def subscribe_pending_txs(self) -> Iterator["PendingTx"]:
        """Yields hydrated pending txs as they enter our node's mempool view.
        Uses eth_subscribe('newPendingTransactions') then eth_getTransactionByHash."""

    def get_peers(self) -> list["PeerInfo"]:
        """admin_peers snapshot. We poll this every ~5s and store the IP→enode
        map so per-tx announcement attribution works even when peers churn."""

    def get_block_by_tx(self, tx_hash: str) -> Optional["BlockRef"]:
        """Returns (block_number, block_timestamp_unix) once the tx is mined,
        else None. Used for Layer 2."""


# listener/listener/filter.py
MAGIC = b"\x4D\x45\x44\x41"

def is_media_auth_tx(tx_input: bytes) -> bool:
    """True iff calldata starts with magic + version 0x01."""

def parse_bundle(tx_input: bytes) -> Optional["CaptureBundle"]:
    """Parses 133-byte payload to (hash, pubkey, sig). Returns None on mismatch.
    Tolerates trailing bytes for forward compatibility."""


# listener/listener/peers.py
@dataclass
class PeerAnnouncement:
    tx_hash: str
    peer_enode: str
    peer_ip: str
    received_at_ns: int      # time.monotonic_ns at observation
    delta_ms: float | None   # ms since FIRST observed announcement of this tx
    geo: "GeoPoint | None"   # resolved at write time

def record_announcement(ann: PeerAnnouncement) -> None:
    """Idempotent insert on (tx_hash, peer_enode, received_at_ns)."""

def first_hop_set(tx_hash: str, window_ms: int = 500) -> list[PeerAnnouncement]:
    """Peers that announced within window_ms of the first observed announcement.
    Honest about its limits: this is our node's view, not the publisher's view."""

def cluster_centroid(peers: list[PeerAnnouncement]) -> tuple[GeoPoint, float] | None:
    """Returns (centroid, spread_km) using arithmetic mean of lat/lon for the
    centroid (good enough for <2000 km spreads) and max pairwise haversine for
    spread. None if fewer than 2 peers have geo. Phase 1 deliberately uses the
    naive centroid; weighted-by-arrival-time is a Phase 1.5 experiment."""


# listener/listener/geoip.py
@dataclass
class GeoPoint:
    lat: float
    lon: float
    country: str
    city: str | None

def lookup(ip: str) -> GeoPoint | None:
    """MaxMind GeoLite2-City. None for RFC1918, loopback, IPv6 ULAs, and
    unresolvable IPs. In-process LRU cache, 10k entries."""


# listener/listener/verify.py
def verify_capture_signature(bundle: "CaptureBundle") -> bool:
    """Re-verifies bundle.signature is a valid ed25519 sig over bundle.content_hash
    by bundle.public_key. Pure crypto; no chain access. This is Layer 1."""


# listener/listener/api.py
class GeoReport(BaseModel):
    tx_hash: str
    layer1_signature_valid: bool
    layer2_block_number: int | None
    layer2_block_timestamp: int | None
    layer3_first_hop_count: int
    layer3_centroid: GeoPoint | None
    layer3_spread_km: float | None
    layer3_confidence: Literal["high", "medium", "low", "unknown"]
    layer3_self_loop_detected: bool
    raw_announcements: list[PeerAnnouncement]
    listener_id: str               # which listener produced this report
    listener_geo: GeoPoint         # so verifier can show "as observed from $LISTENER"

@app.get("/report/{tx_hash}")
async def get_report(tx_hash: str) -> GeoReport:
    """Layer 1: re-verify sig.
       Layer 2: chain timestamp via get_block_by_tx (None if not yet mined).
       Layer 3: cluster centroid + spread + confidence label.
       Confidence rule (v1 — tune empirically):
         high   : ≥5 distinct first-hop peers AND spread < 500 km
         medium : ≥3 first-hop peers AND spread < 1500 km
         low    : ≥1 first-hop peer
         unknown: 0 first-hop peers (we missed the broadcast or self-loop)
       self_loop_detected: true iff first announcement source is this listener's
       own node enode. Surfaces 'publisher and listener are the same machine.'"""
```

---

## 3. Dependencies + rationale

### Chain: **Ethereum Sepolia testnet (L1)**

Picked because devp2p gossip mempool is the protocol behavior the geography signal depends on. v0's recommendation of Optimism Sepolia was wrong — sequencer-based, no gossip topology. Ruled out: Solana (TPU is leader-based), every L2 (sequencer-based), Polygon PoS (gossip exists but sparser node count), Bitcoin testnet (gossip exists but block-time and tooling overhead too high for a weekend).

Faucet: Alchemy Sepolia faucet (1 ETH/day, no captcha if you have an Alchemy free account) or Google Cloud's faucet. ~0.05 ETH covers the whole prototype run.

### P2P client: **geth-sepolia**

Not building our own libp2p stack. geth participates in devp2p mempool gossip natively; we observe via `admin` and `txpool` namespaces. Erigon is also fine but geth's `admin_peers` JSON shape is what web3.py expects out of the box.

Disk: Sepolia full snap-sync is ~150GB at time of writing; ssd-required. Light client mode (LES) does NOT work for our purposes — light clients don't participate in mempool gossip. Phase 1 requires a full node.

### Crypto

- **`@noble/ed25519`** for the device signature (browser, Node, audited, pure-JS, no WASM build step). Same library Cosmos SDK and Ledger use.
- **SubtleCrypto** for SHA-256 in browser; **`hashlib`** in listener. No third-party hash deps.
- **`viem`** for tx construction in client. Smaller and more type-safe than ethers v6; ergonomics for low-level calldata are better. ethers v6 is acceptable fallback.
- **`web3.py`** for listener's geth interaction — standard, IPC supported, subscriptions work.
- **`coincurve`** (optional, listener-side) only if we want to verify Sepolia tx signatures ourselves. Not needed for Phase 1 since we trust the chain-mined fact.

### Storage: **Nothing**

No IPFS in Phase 1. The video file stays on the user's machine. Only the bundle (133 bytes) goes on-chain. IPFS adds operational complexity (running a node, picking a gateway, dealing with web3.storage's free tier shutdown) that doesn't help answer the geography question. Defer to Phase 2.

### GeoIP: **MaxMind GeoLite2-City**

Free with attribution. Updated weekly. License key required (free signup). Better accuracy than IP2Location free tier for our use case. Alternative: **ipinfo.io** API (free tier 50k/mo) if we don't want a 70MB local database — but local mmdb avoids per-request latency that would corrupt our arrival-time measurements.

### Bundling: **esbuild**

One file, ~50ms builds, no config beyond a build script. No vite, no webpack, no React. The capture client and verifier are each <500 lines of code; framework overhead is wasted time.

### Listener API: **FastAPI + uvicorn**

Standard, gives us pydantic models for free, async-ready when we eventually expose to the public. Flask would also work; FastAPI is the cleaner choice given the report shape.

### Database: **SQLite (stdlib)**

Schema fits in 4 tables (txs, peer_announcements, peer_directory, runs). No need for Postgres. WAL mode for concurrent listener-writer + api-reader.

---

## 4. Build plan

Each step ≤90 min. Total: 19 hrs work-time. Wall-clock is longer because S2 (geth sync) backgrounds while you do S1, S3-S6.

| # | Step | Time | Notes |
|---|---|---|---|
| S1 | `git init`, repo skeleton, README stub, .gitignore, AGPL LICENSE | 60 | Repo private at first |
| S2 | Boot `geth-sepolia` on laptop with `--syncmode snap`, start syncing | 60 | Sync runs ~6-8 hrs in background; do not block other steps |
| S3 | Generate burner wallet, fund via Alchemy faucet, send a smoke-test tx via local geth's HTTP RPC | 90 | Validates chain access end-to-end before writing client code |
| S4 | Client: `crypto.ts` — keypair gen/load, SHA-256, sign. Test in browser console | 90 | No DOM yet |
| S5 | Client: `encoding.ts` + `capture.ts` — bundle layout, file→hash→bundle. Unit-test encode/decode round-trip | 90 | |
| S6 | Client: `chain.ts` + minimal `index.html` + `main.ts`. End-to-end: file in → tx broadcast → tx hash printed | 60 | Confirm tx appears on Sepolia Etherscan |
| S7 | Listener: project skeleton, `node.py`, IPC connection, log every pending tx hash | 90 | |
| S8 | Listener: `filter.py` — magic detection, bundle parse. SQLite schema + first writes | 90 | |
| S9 | Listener: `peers.py` — per-tx peer announcement ledger. The geography core | 90 | This is where the experiment is actually built |
| S10 | Listener: `geoip.py` — MaxMind download, IP→GeoPoint, plumb into peer ledger | 60 | |
| S11 | Listener: cluster centroid + spread + confidence rules + self-loop detector | 90 | |
| S12 | Listener: `api.py` — FastAPI `/report/{tx_hash}`, returns GeoReport JSON | 60 | |
| S13 | Verifier UI: paste tx hash → fetch report → render layered verdict | 90 | Reuse client's `crypto.ts` and `encoding.ts` for client-side sig re-verify |
| S14 | Hetzner Frankfurt VPS: Ubuntu, geth-sepolia (snap-sync starts on VPS in background), listener clone, second `/report` endpoint | 90 | Cuttable but the experiment is much weaker without it |
| S15 | Experiment A: Ben in NJ broadcasts 5 times. Compare both listeners' centroids. Log to `experiments-log.md` | 60 | First real signal |
| S16 | Experiment B: Ben broadcasts via WireGuard tunnel to Frankfurt VPS. Watch centroid shift | 60 | VPN distinguishability test |
| S17 | Experiment C (variance): 10 broadcasts over 24 hrs from NJ, no VPN. Measure consistency | 60 | Wall-clock dominated; actual work ~30 min spread across the day |
| S18 | Run `tools/measure_centroid_accuracy.py` and `tools/peer_dominance.py` over the full log. Decide pass/fail/pivot | 90 | |
| S19 | Write up results in `experiments-log.md`. Decide what Phase 2 looks like | 60 | |

**Total work time: 19 hrs.** Drop S14 to fit 17.5 hrs single-listener; the price is a weaker conclusion (you can't separate signal from listener bias).

**Critical-path warning:** S2 takes 6-8 wall-clock hours to fully sync. Start it Friday evening so the rest of the weekend runs against a synced node. If you start S2 Saturday morning you'll be blocked until afternoon.

---

## 5. Pass/fail criteria + measurement tooling

### v0 §8 verbatim

- **Pass:** Real-publisher cluster centroid within ~500 km of true location, ≥80% of runs. VPN obviously distinguishable (cluster is at VPN endpoint, not publisher).
- **Soft pass:** ~1000 km accuracy, but consistent enough to surface as "low/medium/high confidence" labels. Project continues with honesty about resolution.
- **Fail:** Cluster is dominated by 3-5 popular nodes everywhere, signal is noise. Project pivots — geography becomes optional, capture+timestamp becomes the value.

### Tooling per criterion

**Pass — centroid accuracy:**
- `tools/measure_centroid_accuracy.py` reads the JSONL `experiments-log.md` companion file (`runs.jsonl`), computes haversine distance between each run's centroid and the recorded `publisher_truth_lat/lon`, outputs CSV with mean / median / p80 / p95.
- Pass threshold: median ≤ 500 km AND p80 ≤ 500 km, computed from BOTH listener vantage points independently. If only the local listener passes and Frankfurt fails, that's listener-bias dominance — soft fail.

**Pass — VPN distinguishability:**
- `tools/vpn_distinguishability.py` matches paired runs (same publisher, with vs without VPN) by `run_id_pair`. Computes centroid delta (haversine). Reports the fraction of pairs with delta > 1500 km.
- Pass threshold: ≥80% of pairs show delta > 1500 km when VPN is in Frankfurt and publisher is in NJ.

**Soft pass:**
- Same scripts, looser thresholds (median ≤ 1000 km, ≥60% VPN distinguishability). If we hit soft pass, geography survives as a labeled signal but we stop calling it "attestation" and call it "consistency check."

**Fail — peer dominance:**
- `tools/peer_dominance.py` aggregates first-hop peer enodes across ALL runs (Ben's NJ + friend's Tel Aviv if Phase 1.1 lands + VPN runs). Computes the share of first-hop hits going to the top-5 most-frequent peers.
- Fail signal: top-5 peers cover >60% of first-hop hits across geographically diverse publishers. This means the "geography" we measured is "the top-5 most-connected nodes on Sepolia" and has nothing to do with the publisher.

### `runs.jsonl` schema

```json
{
  "run_id": "2026-05-09-01",
  "run_id_pair": "2026-05-09-01_pair",
  "publisher_truth_lat": 40.86,
  "publisher_truth_lon": -74.16,
  "publisher_truth_label": "Clifton NJ",
  "publisher_via": "direct" | "vpn-frankfurt" | "tor",
  "tx_hash": "0x...",
  "broadcast_at_unix": 1747776000,
  "listener_id": "ben-laptop" | "hetzner-fra1",
  "first_hop_count": 7,
  "centroid_lat": 41.2,
  "centroid_lon": -74.5,
  "spread_km": 380,
  "confidence": "high",
  "self_loop_detected": false,
  "raw_peers_csv_path": "data/runs/2026-05-09-01_ben-laptop.csv"
}
```

One JSONL line per (run, listener) pair. `tools/*` consume this directly.

---

## 6. Open questions ranked by urgency

### Must decide BEFORE Phase 1 starts

1. **Chain: Sepolia confirmed?** v1 picks it (§0.1). Decide before S2; geth flavor depends on it. Default: Sepolia.
2. **Single vs two listeners?** v1 recommends two (§0.3). Decide before S14; affects whether Hetzner account+VPS is provisioned. Default: two. Cuttable to one if budget bites, but document the weaker conclusion.
3. **Faucet source for burner ETH.** Alchemy Sepolia faucet requires a free account. Google Cloud's faucet is faster. Decide before S3.
4. **GitHub repo private or public from day 1?** Private during Phase 1 means license decision can wait (§6.6). Public from day 1 forces license decision before S1. Default: private during Phase 1.

### Can defer to Phase 2

5. **Project name.** v0 §11.1's "Witness" conflicts with witness.org. Better candidates not in v0: *Bystander*, *FirstHop*, *Earshot*, *Knownfrom*. Reserve a placeholder GitHub org (`media-auth-prototype` is fine) and rename later.
6. **License — Apache 2.0 vs AGPL-3.0.** v1 leans **AGPL-3.0** (§0.4). Defers cleanly until repo goes public.
7. **Real name vs pseudonym.** Repo private = no public surface = decision can wait. If Phase 1 results are publishable (signal works), the question matters BEFORE writing the manifesto, not before writing code.
8. **Fork ProofMode vs build clean.** Phase 1 is web-based; ProofMode is mobile. Doesn't intersect. Real decision in Phase 2.
9. **Storage layer.** No IPFS in Phase 1 (§3). Phase 2 question: own IPFS node vs Pinata vs Arweave vs Filecoin. web3.storage's free tier is gone, simplifying the choice marginally.

### New questions surfaced by v1 (not in v0)

10. **Listener public exposure.** If the listener API is the verifier's source of truth, the listener becomes a single point of trust the project explicitly opposes. Phase 1 acceptable: listener is private to Ben + the verifier UI hits Ben's listener. Phase 5 (decentralization) is the long-term answer. Document the temporary trust assumption in `threat-model-phase1.md`.
11. **MaxMind license key vs ipinfo.io API.** Both free at our volume. mmdb has lower latency (matters for arrival-time precision). Default: mmdb.
12. **Self-loop default behavior.** When publisher and listener are the same node, the listener observes its own broadcast first from itself. Should the report include "self-loop detected" as a flag (and refuse to give a centroid)? v1 says yes. Document.

---

## 7. "Show me the bug" experiments

Three adversarial scenarios the prototype must survive. Run each at least 3 times before declaring pass/fail.

### Experiment A — VPN exit point dominance

**Setup:** Ben in Clifton NJ. All laptop traffic routed through a WireGuard tunnel to Hetzner Frankfurt VPS. Local geth's outbound peer connections traverse the tunnel — from the network's perspective, Ben's node is in Frankfurt.

**Hypothesis:** The cluster centroid for Ben's broadcasts shifts from NJ-area (~40.86, -74.16) to Frankfurt-area (~50.11, 8.68). Centroid delta should exceed 6000 km.

**What proves the design:** Centroid delta > 1500 km in ≥80% of paired runs. This validates the **core claim** — geography signal reflects where the gossip is actually originating, not what `whatismyip.com` says.

**What breaks the design:** Centroid stays NJ-biased even with VPN active. That means the listener's local peer topology dominates and we're measuring listener bias, not publisher position. If this happens, the second listener (Hetzner) result decides: if Frankfurt-listener also reports NJ-centroid for Ben's VPN'd broadcast, the whole peer-geography premise is broken and the project pivots per v0 §8 fail clause.

**Cost:** Hetzner VPS already provisioned for S14. WireGuard config is 10 min.

### Experiment B — Self-loop / publisher-and-listener collusion

**Setup:** Ben runs the publisher script AND the listener on the same laptop, against the same local geth.

**Hypothesis:** The listener's view shows the local node as the source of the announcement (peer enode = own enode). No "first hop" exists in the gossip sense — the tx originated where the listener is observing. The naive cluster math will report a tight centroid AT the listener's location, falsely implying "trustworthy local geography signal."

**What proves the design:** The listener detects self-loop (`raw_announcements[0].peer_enode == listener.own_enode` or peer IP is loopback) and sets `self_loop_detected: true`, refusing to issue a confidence label. The verifier UI displays "self-published — geography unverifiable."

**What breaks the design:** The listener silently reports a high-confidence centroid because the geography of Ben's laptop happens to match Ben's claim. This is the most likely accidental false-positive in the prototype. Forces the self-loop detector into v1.

**Cost:** Free; trivial to set up.

### Experiment C — Capture-elsewhere, broadcast-here decoupling

**Setup:** Ben (in NJ) signs a content bundle locally with his ed25519 key. Sends the **already-signed bundle** to a friend in Tel Aviv via Signal. Friend pastes the bundle into her local capture client (running her own geth-sepolia) and broadcasts.

**Hypothesis:** The protocol cannot distinguish "captured in Tel Aviv, broadcast in Tel Aviv" from "captured anywhere, signed by Ben's NJ key, broadcast in Tel Aviv." The first-hop centroid will correctly report Tel Aviv (the broadcast location). Layer 1 sig will validate (Ben's NJ key, real signature). Nothing in Phase 1 reveals the capture/broadcast geography decoupling.

**What proves the design:** Phase 1 honestly documents in `threat-model-phase1.md` and the verifier UI: **"Geography reflects broadcast time, not capture time. Capture-time geography requires Phase 2 device-bound signing inside a secure enclave."** Add this as a yellow caveat banner in the verifier UI.

**What breaks the design:** The verifier UI implies the geography corresponds to capture. Anyone reading the UI thinks "this video was filmed in Tel Aviv" when actually only the broadcast was. This is the most dangerous overclaim and Phase 1 must not make it.

**Cost:** Need one cooperating remote tester. If no friend in Tel Aviv is reachable on the prototype weekend, run a degraded version: Ben on his phone hotspot vs Ben's home cable. Same decoupling principle, weaker geographic signal.

### Bonus Experiment D — Public RPC laundering (the real-world failure mode)

**Setup:** Ben broadcasts via Alchemy's public Sepolia RPC instead of his local geth.

**Hypothesis:** The first-hop peers as observed by both listeners cluster around Alchemy's data center geography, not Ben's. The publisher's location is invisible.

**What proves the design:** Centroid is at Alchemy's east-coast US data center, NOT at Ben's house, despite Ben actually being at his house. The cluster is also unusually tight (one source IP) — flag this as `confidence: low` because spread < 100 km but the source is suspiciously a known cloud-hosted IP range.

**Forces a Phase 2 design constraint:** Production users cannot submit through public RPC providers. Either (a) ship a node-light-client embedded in the mobile app, (b) ship a network of friendly relay nodes that don't centralize at one provider, or (c) accept that geography is a "user runs their own node" feature and most users won't get it. This is the most important real-world finding the prototype can produce — even if A/B/C all pass, D defines what shippable consumer Phase 2 looks like.

**Cost:** Free; just point the client at `https://sepolia.g.alchemy.com/v2/...` instead of localhost.

---

## 8. What Phase 1 explicitly does NOT prove

For `threat-model-phase1.md`. Restating to keep us honest:

- **Not capture authenticity in any meaningful sense.** A web-app file upload proves nothing about whether a phone's camera produced the bytes. Phase 1's signature only proves "someone holding this device key signed this hash." Capture authenticity is Phase 2 (mobile + secure enclave).
- **Not geography of capture.** Phase 1 measures geography of **broadcast**. Capture and broadcast can be decoupled (Experiment C). Phase 2 must bind them by signing inside a tamper-resistant enclave at capture time.
- **Not resistance to state-level adversaries.** A nation-state running 50 Sepolia nodes inside Tehran can manufacture a "first-hop cluster in Tehran" for any tx. v0 §4 names this; v1 doesn't try to defeat it.
- **Not deepfake detection.** A deepfake video, played on a screen, filmed by a real phone, signed correctly, broadcast correctly, will pass every layer. Mitigations exist (sensor pattern noise, screen-detection ML) and they are out of scope for Phase 1, deferred to v0 §9 Phase 6.
- **Not identity binding.** Device key ≠ person. Phase 1 deliberately avoids requiring identity proofs.

---

## 9. Decision summary — what to commit to before S1

If Ben opens this Friday evening and wants to start S1 by 8pm:

1. Chain: **Sepolia.** (default; matches §0.1)
2. Listeners: **two** (Ben's laptop + Hetzner Frankfurt VPS). If budget says one, pick laptop and accept weaker conclusion.
3. Faucet: **Alchemy Sepolia.** Sign up for free Alchemy account if not already.
4. Repo: **private during Phase 1.**
5. License: **AGPL-3.0** when public; placeholder file for now.
6. Project name: **`media-auth`** as repo placeholder; final name decision in Phase 2.
7. IPFS: **none** in Phase 1.
8. Crypto libs: **`@noble/ed25519` + `viem` + `web3.py` + MaxMind GeoLite2-City.**

If any of these change, the file tree and build plan in §1/§4 are minimally affected — only S2, S3, S14 touch infrastructure choice.

---

## 10. What this thread can do next

After Ben reviews this doc:

- Open issues to capture: chain decision, listener decision, repo visibility decision, faucet account creation
- Pre-S1 prep checklist (~15 min total): GitHub repo created, Alchemy account, Hetzner account if going two-listener, MaxMind license key requested
- Optional: I can draft `threat-model-phase1.md` and the AGPL'd `README.md` skeleton in a follow-up so S1 is just `git init` + paste

Whichever of those you want, ask. Otherwise this is the spec — go build.
