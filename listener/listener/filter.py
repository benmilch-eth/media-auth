"""filter.py — Magic detection + bundle parsing for media-auth txs.

See docs/prototype-scope-v1.md §2 (Listener > filter). Build step S8.

Bundle layout: magic(4) || version(1) || hash(32) || pubkey(32) || sig(64) = 133 bytes
Magic = "MEDA" = 0x4D 0x45 0x44 0x41

Pure functions; no I/O. Same code path runs against hardhat (mock) and Sepolia.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Optional

MAGIC = b"\x4D\x45\x44\x41"
VERSION = 0x01
BUNDLE_LEN = 133

# Field offsets (within the calldata bytes)
_OFF_HASH = 5
_OFF_PUBKEY = 37
_OFF_SIG = 69
_OFF_END = 133


@dataclass
class CaptureBundle:
    content_hash: bytes  # 32
    public_key: bytes    # 32
    signature: bytes     # 64


def is_media_auth_tx(tx_input: bytes) -> bool:
    """True iff calldata starts with MAGIC (4 bytes) + VERSION (1 byte = 0x01).

    Tolerates trailing bytes; only the prefix is checked. Returns False on any
    short input. Never raises.
    """
    if len(tx_input) < 5:
        return False
    return tx_input[0:4] == MAGIC and tx_input[4] == VERSION


def parse_bundle(tx_input: bytes) -> Optional[CaptureBundle]:
    """Parses 133-byte payload to (hash, pubkey, sig). Returns None if the magic
    or version doesn't match, or if there are fewer than 133 bytes. Trailing
    bytes beyond 133 are ignored for forward compatibility.
    """
    if not is_media_auth_tx(tx_input):
        return None
    if len(tx_input) < BUNDLE_LEN:
        return None
    return CaptureBundle(
        content_hash=bytes(tx_input[_OFF_HASH:_OFF_PUBKEY]),
        public_key=bytes(tx_input[_OFF_PUBKEY:_OFF_SIG]),
        signature=bytes(tx_input[_OFF_SIG:_OFF_END]),
    )
