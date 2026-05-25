"""node.py — Web3.py async client to a JSON-RPC node (hardhat or geth).

Same module powers BOTH the hardhat-local mock listener and the eventual
Sepolia listener. Switching between them is one factory call:

    # hardhat (development, today)
    async with GethConnection.from_websocket("ws://127.0.0.1:8545") as conn:
        ...

    # geth-sepolia (production, post-SSD)
    async with GethConnection.from_ipc(r"C:\\...\\geth-data\\geth.ipc") as conn:
        ...

See docs/prototype-scope-v1.md §2 (Listener > GethConnection). Build step S7.

Web3.py v7+ async API. WebSocketProvider is the right primitive for the mock
because hardhat exposes WS at the same port as HTTP. The IPC path lights up
when the SSD arrives and geth is running.
"""
from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import AsyncIterator, Optional

from web3 import AsyncWeb3, WebSocketProvider
from web3.exceptions import TransactionNotFound

# Hardhat default chain id; Sepolia is 11155111.
CHAIN_ID_HARDHAT = 31337
CHAIN_ID_SEPOLIA = 11155111
ALLOWED_CHAIN_IDS = {CHAIN_ID_HARDHAT, CHAIN_ID_SEPOLIA}


@dataclass
class PendingTx:
    """A transaction observed in the mempool of our connected node."""

    tx_hash: str            # 0x-prefixed lowercase hex
    from_addr: str
    to_addr: Optional[str]
    input_hex: str          # 0x-prefixed lowercase hex
    input_bytes: bytes      # raw calldata, ready for filter.is_media_auth_tx
    received_at_ns: int     # time.monotonic_ns at observation


@dataclass
class PeerInfo:
    """A peer of our connected node, as returned by admin_peers.

    Only populated by the geth path. Hardhat does not expose admin_peers and
    has no peer mesh; the mock returns an empty list.
    """

    enode: str
    ip: str
    name: str               # client identifier string
    seen_at_ns: int


@dataclass
class BlockRef:
    number: int
    timestamp_unix: int


def _to_hex_str(value) -> str:
    """Normalize web3.py's HexBytes / str / bytes returns to 0x-prefixed lowercase hex."""
    if isinstance(value, bytes):
        return "0x" + value.hex()
    if isinstance(value, str):
        return value.lower() if value.startswith("0x") else "0x" + value.lower()
    # HexBytes has .hex() returning a 0x-prefixed string in web3.py
    return value.hex()


def _to_bytes(value) -> bytes:
    """Normalize HexBytes / str / bytes to raw bytes."""
    if isinstance(value, bytes):
        return bytes(value)
    if isinstance(value, str):
        s = value.removeprefix("0x")
        return bytes.fromhex(s)
    return bytes(value)


class GethConnection:
    """Async wrapper around an AsyncWeb3 connection to either hardhat or geth.

    Constructed via the from_websocket / from_ipc classmethods, both of which
    are async context managers. The wrapped connection is opened on entry and
    closed on exit.
    """

    def __init__(self, w3: AsyncWeb3) -> None:
        self.w3 = w3

    # ------------------------------------------------------------------
    # Factories
    # ------------------------------------------------------------------

    @classmethod
    @asynccontextmanager
    async def from_websocket(cls, url: str) -> AsyncIterator["GethConnection"]:
        """Open a WebSocket connection to a JSON-RPC node.

        Used by the hardhat mock (ws://127.0.0.1:8545). Will also work against
        geth-sepolia if started with --ws --ws.api eth,net,web3 (alternative
        to the IPC path; IPC is preferred on the same machine).
        """
        async with AsyncWeb3(WebSocketProvider(url)) as w3:
            if not await w3.is_connected():
                raise RuntimeError(f"could not connect to {url}")
            chain_id = await w3.eth.chain_id
            if chain_id not in ALLOWED_CHAIN_IDS:
                raise RuntimeError(
                    f"unexpected chain_id {chain_id}; expected one of {ALLOWED_CHAIN_IDS}"
                )
            yield cls(w3)

    @classmethod
    @asynccontextmanager
    async def from_ipc(cls, path: str) -> AsyncIterator["GethConnection"]:
        """Open an IPC connection to a local geth-sepolia node.

        Lights up when the SSD arrives and geth-sepolia is synced. Web3.py v7
        AsyncIPCProvider supports the persistent connection pattern needed for
        eth_subscribe.
        """
        from web3 import AsyncIPCProvider  # local import — module isn't on
                                            # the import path until the user
                                            # has web3>=7 and Windows IPC works.
        async with AsyncWeb3(AsyncIPCProvider(path)) as w3:
            if not await w3.is_connected():
                raise RuntimeError(f"could not connect to IPC at {path}")
            chain_id = await w3.eth.chain_id
            if chain_id != CHAIN_ID_SEPOLIA:
                raise RuntimeError(f"expected Sepolia (11155111), got {chain_id}")
            yield cls(w3)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def chain_id(self) -> int:
        return await self.w3.eth.chain_id

    async def block_number(self) -> int:
        return await self.w3.eth.block_number

    async def subscribe_pending_txs(self) -> AsyncIterator[PendingTx]:
        """Yield hydrated PendingTx objects as they enter our node's mempool view.

        Uses eth_subscribe('newPendingTransactions') — supported by both hardhat
        (over WS) and geth (over IPC or WS). For each tx hash received, fetches
        the full transaction via eth_getTransactionByHash so the caller can run
        filter.is_media_auth_tx on the raw calldata.

        Note on hardhat semantics: with auto-mining (the default), txs spend
        only milliseconds in the mempool before being mined into a block. The
        subscription still fires for them, so the listener pipeline is
        exercised even without long mempool dwell time. Production Sepolia
        will give us the real propagation latencies that matter for L3.

        Compatibility note (2026-05-18 v3 — block-polling mode):

        Originally this used `eth_subscribe('newPendingTransactions')`. Two
        Hardhat-vs-geth differences caused that to fail:

        (1) Web3.py 7.x's `eth.subscribe(...)` API appends a boolean
            `full_transactions=false` second param. Geth accepts; Hardhat's
            Rust-based RPC rejects with "expected struct LogFilterOptions".

        (2) Hardhat's default mining mode (`auto: true, interval: 0`) mines
            incoming txs IMMEDIATELY, bypassing the mempool — so
            `newPendingTransactions` never fires for auto-mined txs at all.

        We then tried `eth_subscribe('newHeads')` via `make_request`. Hardhat
        accepted the subscribe call (and returned a sub_id), but
        `socket.process_subscriptions()` didn't deliver notifications for it —
        web3.py 7.x's subscription routing appears to require the subscription
        to have been registered through `eth.subscribe()` (which we can't use
        due to (1)). Bypassing the high-level API breaks the message routing.

        Final approach: **block-polling.** No subscriptions at all. Poll for
        the latest block number every 100ms; when it advances, fetch new
        blocks and yield their txs. Bulletproof — works against any JSON-RPC
        node regardless of subscription quirks. Latency is up to 100ms which
        is fine for both Hardhat (auto-mining) and Sepolia (12s blocks). Once
        we migrate to geth-sepolia we can revisit eth_subscribe via the
        web3.py API directly (geth accepts the standard call shape).

        Poll interval is conservative (100ms = 10 Hz). Increase to 50ms or 25ms
        if needed for tighter measurement; lowering increases RPC traffic but
        the request is cheap on a local node.
        """
        POLL_INTERVAL_SEC = 0.1

        # Initialize at current head so we don't re-process history on startup.
        last_block = await self.w3.eth.block_number

        while True:
            await asyncio.sleep(POLL_INTERVAL_SEC)
            try:
                current_block = await self.w3.eth.block_number
            except Exception as exc:
                # Transient RPC error; back off briefly and retry.
                print(f"[node] block_number poll error: {exc}; retrying in 1s")
                await asyncio.sleep(1.0)
                continue

            if current_block <= last_block:
                continue

            # Process every new block since last poll (typically 1, occasionally
            # more if the chain advanced multiple blocks between polls).
            for block_num in range(last_block + 1, current_block + 1):
                try:
                    block = await self.w3.eth.get_block(block_num, full_transactions=True)
                except Exception as exc:
                    print(f"[node] get_block({block_num}) error: {exc}; skipping")
                    continue

                received_at_ns = time.monotonic_ns()
                txs = block.get("transactions", [])
                for tx in txs:
                    # tx may be: (a) an AttributeDict / Mapping (full tx data),
                    # (b) a HexBytes / str (just the hash, if full_transactions
                    # was ignored). Filter the hash-only case by checking for
                    # the "input" field, which is only present on full data.
                    try:
                        tx_input = tx["input"]
                    except (TypeError, KeyError):
                        continue
                    input_bytes = _to_bytes(tx_input)
                    yield PendingTx(
                        tx_hash=_to_hex_str(tx["hash"]),
                        from_addr=tx.get("from", ""),
                        to_addr=tx.get("to"),
                        input_hex="0x" + input_bytes.hex(),
                        input_bytes=input_bytes,
                        received_at_ns=received_at_ns,
                    )

            last_block = current_block

    async def get_peers(self) -> list[PeerInfo]:
        """admin_peers snapshot. Geth-only; hardhat returns []."""
        try:
            raw_peers = await self.w3.geth.admin.peers()
        except Exception:
            # admin namespace not exposed (hardhat) or method unavailable
            return []

        seen_at_ns = time.monotonic_ns()
        peers: list[PeerInfo] = []
        for p in raw_peers:
            enode = p.get("enode") or p.get("id", "")
            network = p.get("network", {})
            ip = (network.get("remoteAddress") or "").split(":")[0]
            name = p.get("name", "")
            peers.append(PeerInfo(enode=enode, ip=ip, name=name, seen_at_ns=seen_at_ns))
        return peers

    async def get_block_by_tx(self, tx_hash: str) -> Optional[BlockRef]:
        """Returns BlockRef once the tx is mined, else None.

        Used for Layer 2 (chain timestamp). Idempotent and cheap to call
        repeatedly while waiting for inclusion.
        """
        try:
            receipt = await self.w3.eth.get_transaction_receipt(tx_hash)
        except TransactionNotFound:
            return None
        if receipt is None:
            return None
        block_number = receipt.get("blockNumber")
        if block_number is None:
            return None
        block = await self.w3.eth.get_block(block_number)
        return BlockRef(number=block_number, timestamp_unix=block["timestamp"])
