"""mock/listen.py — Hardhat-local listener runner.

This is a THIN runner. All real logic lives in `listener/listener/*.py`.
The mock and the eventual production listener share the same modules; the
only thing that changes is the factory call below:

    # development (today, hardhat)
    GethConnection.from_websocket("ws://127.0.0.1:8545")

    # production (post-SSD, geth-sepolia)
    GethConnection.from_ipc(r"C:\\...\\geth-data\\geth.ipc")

What this exercises:
  - listener.node.GethConnection.subscribe_pending_txs    (RPC plumbing)
  - listener.filter.is_media_auth_tx                      (magic detection)
  - listener.filter.parse_bundle                          (calldata parsing)
  - listener.verify.verify_capture_signature              (ed25519 math)
  - listener.node.GethConnection.get_block_by_tx          (chain timestamp)

What this does NOT exercise (no peer mesh in hardhat):
  - listener.peers (per-tx peer announcement ledger, cluster centroid)
  - listener.geoip (MaxMind IP→GeoPoint)
  These get unit tests against synthetic inputs in S9–S10 and real-network
  validation against Sepolia in S15+.

Setup (one-time):
    cd listener && pip install -e .
    cd ../mock && npm install

Run loop (three terminals):
    Terminal 1:  cd mock && npx hardhat node
    Terminal 2:  cd mock && python listen.py
    Terminal 3:  cd mock && node broadcast-fake.mjs
                 cd mock && node broadcast-signed.mjs
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# Make the listener package importable when running this file directly,
# without requiring `pip install -e ../listener`. If you HAVE done the
# editable install, this is a no-op.
_LISTENER_ROOT = Path(__file__).resolve().parent.parent / "listener"
if _LISTENER_ROOT.exists() and str(_LISTENER_ROOT) not in sys.path:
    sys.path.insert(0, str(_LISTENER_ROOT))

from listener.filter import is_media_auth_tx, parse_bundle  # noqa: E402
from listener.node import GethConnection  # noqa: E402
from listener.verify import verify_capture_signature  # noqa: E402

# The one URL constant that changes between mock and production.
HARDHAT_WS_URL = "ws://127.0.0.1:8547"  # 8545 + 8546 reserved for geth-sepolia (http + ws)


async def watch(conn: GethConnection) -> None:
    print(f"[listen] polling new blocks on chain_id={await conn.chain_id()} (100ms interval)")
    print("[listen] watching for media-auth txs (MEDA prefix, version 0x01)…")
    print("[listen] press Ctrl+C to exit\n")

    seen = 0
    matched = 0
    async for tx in conn.subscribe_pending_txs():
        seen += 1
        if not is_media_auth_tx(tx.input_bytes):
            # Most txs on a real network won't match; on hardhat they all should.
            # Quiet log to keep output readable.
            print(f"[listen] tx {tx.tx_hash}  (not media-auth, skipping)")
            continue

        bundle = parse_bundle(tx.input_bytes)
        if bundle is None:
            print(f"[listen] tx {tx.tx_hash}  magic ok but bundle parse FAILED")
            continue

        sig_valid = verify_capture_signature(bundle)
        block_ref = await conn.get_block_by_tx(tx.tx_hash)
        matched += 1

        print(f"[listen] media-auth tx #{matched}")
        print(f"  tx_hash:           {tx.tx_hash}")
        print(f"  from:              {tx.from_addr}")
        print(f"  content_hash:      0x{bundle.content_hash.hex()}")
        print(f"  public_key:        0x{bundle.public_key.hex()}")
        print(f"  signature[:16]:    0x{bundle.signature.hex()[:32]}…")
        print(f"  L1 signature_valid: {sig_valid}")
        if block_ref is not None:
            print(f"  L2 block_number:    {block_ref.number}")
            print(f"  L2 block_timestamp: {block_ref.timestamp_unix}")
        else:
            print("  L2 block:           pending (not yet mined)")
        print(f"  total seen={seen}, matched={matched}\n")


async def main() -> None:
    print(f"[listen] connecting to {HARDHAT_WS_URL}")
    try:
        async with GethConnection.from_websocket(HARDHAT_WS_URL) as conn:
            await watch(conn)
    except KeyboardInterrupt:
        print("\n[listen] interrupted, exiting")


if __name__ == "__main__":
    asyncio.run(main())
