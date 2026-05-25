"""main.py — Listener entry point.

Wires GethConnection → filter → verify → db → api into a running service.

Usage:

    # hardhat (development, today)
    LISTENER_MODE=hardhat python -m listener.main

    # geth-sepolia (production, post-SSD)
    LISTENER_MODE=sepolia GETH_IPC_PATH="C:\\...\\geth-data\\geth.ipc" \\
        LISTENER_LAT=40.86 LISTENER_LON=-74.16 \\
        python -m listener.main

Environment variables:

    LISTENER_MODE        "hardhat" (default) or "sepolia"
    LISTENER_ID          identifier for this listener (default "ben-laptop")
    LISTENER_LAT         listener's geo latitude  (default 40.86 — Clifton NJ)
    LISTENER_LON         listener's geo longitude (default -74.16)
    LISTENER_COUNTRY     listener's country code  (default "US")
    LISTENER_CITY        listener's city          (default "Clifton")
    LISTENER_ENODE       listener's own enode (optional; for self-loop detection)
    HARDHAT_WS_URL       hardhat WebSocket URL    (default "ws://127.0.0.1:8545")
    GETH_IPC_PATH        geth IPC socket path     (sepolia mode only)
    DB_PATH              SQLite path              (default DEFAULT_DB_PATH)
    API_HOST             FastAPI bind host        (default "127.0.0.1")
    API_PORT             FastAPI bind port        (default 8765)

Phase 1 SCOPE NOTE:
    The watch loop persists CaptureBundles and the listener's OWN observation
    of each media-auth tx as a single peer announcement. This is enough to
    exercise L1 + L2 + the api layer end-to-end. It is NOT the full S9
    peer-announcement-recording logic — that requires polling geth's txpool
    namespace to see which peers have which txs and recording one
    PeerAnnouncement per (tx, peer) pair. S9 is a future block.

    Against hardhat (no peer mesh), the listener-only observation is the
    only observation possible. detect_self_loop will fire on it and the
    confidence label will be "unknown" — this is correct behavior, not a bug.
"""
from __future__ import annotations

import asyncio
import logging
import os
import sys
from typing import Optional

from .api import ListenerContext, create_app
from .db import DEFAULT_DB_PATH, SqliteLedger
from .filter import is_media_auth_tx, parse_bundle
from .geoip import GeoPoint
from .node import GethConnection
from .peers import PeerAnnouncement

logger = logging.getLogger(__name__)


def _build_listener_context_from_env() -> ListenerContext:
    """Read env vars and build a ListenerContext. Defaults tuned for
    Ben's NJ laptop hardhat-development setup."""
    listener_id = os.environ.get("LISTENER_ID", "ben-laptop")
    listener_lat = float(os.environ.get("LISTENER_LAT", "40.86"))
    listener_lon = float(os.environ.get("LISTENER_LON", "-74.16"))
    listener_country = os.environ.get("LISTENER_COUNTRY", "US")
    listener_city: Optional[str] = os.environ.get("LISTENER_CITY", "Clifton")
    listener_enode = os.environ.get("LISTENER_ENODE") or None  # "" → None
    db_path = os.environ.get("DB_PATH", str(DEFAULT_DB_PATH))

    listener_geo = GeoPoint(
        lat=listener_lat,
        lon=listener_lon,
        country=listener_country,
        city=listener_city,
    )
    ledger = SqliteLedger(db_path)
    return ListenerContext(
        ledger=ledger,
        listener_id=listener_id,
        listener_geo=listener_geo,
        listener_enode=listener_enode,
    )


async def _open_node_connection():
    """Yield a connected GethConnection based on LISTENER_MODE env var.

    Returns the connection inside an async-context-manager so the caller
    uses `async with _open_node_connection() as conn:`.
    """
    mode = os.environ.get("LISTENER_MODE", "hardhat").lower()
    if mode == "hardhat":
        url = os.environ.get("HARDHAT_WS_URL", "ws://127.0.0.1:8545")
        logger.info(f"connecting to hardhat at {url}")
        return GethConnection.from_websocket(url)
    elif mode == "sepolia":
        ipc = os.environ.get("GETH_IPC_PATH")
        if not ipc:
            raise RuntimeError(
                "LISTENER_MODE=sepolia requires GETH_IPC_PATH env var"
            )
        logger.info(f"connecting to geth-sepolia IPC at {ipc}")
        return GethConnection.from_ipc(ipc)
    else:
        raise RuntimeError(f"unknown LISTENER_MODE={mode!r}; expected hardhat or sepolia")


async def watch_loop(conn: GethConnection, ctx: ListenerContext) -> None:
    """Subscribe to pending txs, persist matching media-auth bundles + the
    listener's own observation. See module docstring for Phase 1 scope.

    Runs forever. Caller is expected to spin it up alongside the uvicorn
    server inside an asyncio.gather.
    """
    listener_enode = ctx.listener_enode or "self"
    logger.info(f"watch_loop: listener_id={ctx.listener_id} enode={listener_enode}")
    logger.info(f"watch_loop: chain_id={await conn.chain_id()}")
    logger.info("watch_loop: subscribed to newPendingTransactions; awaiting media-auth txs…")

    matched = 0
    async for tx in conn.subscribe_pending_txs():
        if not is_media_auth_tx(tx.input_bytes):
            continue
        bundle = parse_bundle(tx.input_bytes)
        if bundle is None:
            logger.warning(f"tx {tx.tx_hash}: magic ok but bundle parse failed")
            continue

        # Persist bundle (first writer wins)
        ctx.ledger.upsert_bundle(tx.tx_hash, bundle, tx.received_at_ns)

        # Record the listener's own observation as one peer announcement.
        # In hardhat mode there's no peer mesh so this is the ONLY
        # announcement we'll ever see for this tx; the api will compute
        # self_loop_detected=True and confidence="unknown". Correct.
        # In sepolia mode this is supplemented by gossip-observation peer
        # records (S9 — not built yet).
        ctx.ledger.add(
            PeerAnnouncement(
                tx_hash=tx.tx_hash,
                peer_enode=listener_enode,
                peer_ip="127.0.0.1",
                received_at_ns=tx.received_at_ns,
                delta_ms=None,
                geo=ctx.listener_geo,
            )
        )

        # Try to attach block ref. Most pending txs will not be mined yet
        # (especially on Sepolia); hardhat auto-mines so block ref is
        # usually available immediately.
        block_ref = await conn.get_block_by_tx(tx.tx_hash)
        if block_ref is not None:
            ctx.ledger.update_block_ref(tx.tx_hash, block_ref)

        matched += 1
        logger.info(
            "media-auth tx #%d  hash=%s  block=%s  bundle_pubkey[:8]=%s",
            matched,
            tx.tx_hash,
            block_ref.number if block_ref else "pending",
            bundle.public_key[:8].hex(),
        )


async def _run() -> int:
    """Async main: build context, open node connection, run watch_loop +
    uvicorn server concurrently."""
    import uvicorn  # local import — uvicorn brings stdlib loops/etc, keep
                    # them off the import path of tests that don't need it

    ctx = _build_listener_context_from_env()
    api_host = os.environ.get("API_HOST", "127.0.0.1")
    api_port = int(os.environ.get("API_PORT", "8765"))

    app = create_app(ctx)
    config = uvicorn.Config(
        app,
        host=api_host,
        port=api_port,
        log_level="info",
        loop="asyncio",
    )
    server = uvicorn.Server(config)

    cm = await _open_node_connection()
    async with cm as conn:
        logger.info("listener up — api at http://%s:%d", api_host, api_port)
        # gather() will propagate the first exception. If uvicorn or the
        # watch_loop dies, we exit and the connection context manager
        # closes the WebSocket cleanly.
        await asyncio.gather(
            watch_loop(conn, ctx),
            server.serve(),
        )
    return 0


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        return asyncio.run(_run())
    except KeyboardInterrupt:
        logger.info("interrupted, exiting")
        return 0


if __name__ == "__main__":
    sys.exit(main())
