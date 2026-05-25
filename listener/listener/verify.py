"""verify.py — ed25519 signature verification.

Pure crypto; no chain access. This is Layer 1 of the report.
See docs/prototype-scope-v1.md §2 (Listener > verify).

Same code path runs against hardhat (mock) and Sepolia.
"""
from __future__ import annotations

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .filter import CaptureBundle


def verify_capture_signature(bundle: CaptureBundle) -> bool:
    """Re-verifies bundle.signature is a valid ed25519 signature over
    bundle.content_hash by bundle.public_key.

    Returns True only on a successful verify. Returns False on any error
    (invalid signature, malformed key, wrong key length). Never raises.
    """
    if len(bundle.public_key) != 32 or len(bundle.signature) != 64:
        return False
    try:
        pubkey = Ed25519PublicKey.from_public_bytes(bundle.public_key)
        pubkey.verify(bundle.signature, bundle.content_hash)
        return True
    except (InvalidSignature, ValueError):
        return False
