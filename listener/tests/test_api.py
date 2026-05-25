"""Unit tests for listener.api — FastAPI /report and /health endpoints.

Uses fastapi.testclient.TestClient against a synthetically-seeded
SqliteLedger. No network, no hardhat, no real chain.

Run from the listener/ directory:
    pytest tests/test_api.py -v
"""
from __future__ import annotations

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)
from fastapi.testclient import TestClient

from listener.api import (
    CAVEAT_CAPTURE_VS_BROADCAST,
    CAVEAT_SELF_LOOP,
    ListenerContext,
    create_app,
)
from listener.db import SqliteLedger
from listener.filter import CaptureBundle
from listener.geoip import GeoPoint
from listener.node import BlockRef
from listener.peers import PeerAnnouncement


# Reference geographies (matching test_peers.py)
FRANKFURT = GeoPoint(50.11, 8.68, "DE", "Frankfurt")
HELSINKI = GeoPoint(60.17, 24.94, "FI", "Helsinki")
CLIFTON = GeoPoint(40.86, -74.16, "US", "Clifton")
MANHATTAN = GeoPoint(40.71, -74.01, "US", "New York")
NEWARK = GeoPoint(40.74, -74.17, "US", "Newark")
PHILADELPHIA = GeoPoint(39.95, -75.17, "US", "Philadelphia")
BOSTON = GeoPoint(42.36, -71.06, "US", "Boston")
SINGAPORE = GeoPoint(1.35, 103.82, "SG", "Singapore")
SFO = GeoPoint(37.77, -122.42, "US", "San Francisco")

LISTENER_ENODE = "enode://abc@1.2.3.4:30303"
TX_HASH = "0x" + "ab" * 32  # 0xabab... 66 chars total


def _make_ctx(**overrides) -> ListenerContext:
    ctx_kwargs = dict(
        ledger=SqliteLedger(":memory:"),
        listener_id="test-listener",
        listener_geo=CLIFTON,
        listener_enode=LISTENER_ENODE,
        window_ms=500,
    )
    ctx_kwargs.update(overrides)
    return ListenerContext(**ctx_kwargs)


def _client(ctx: ListenerContext) -> TestClient:
    return TestClient(create_app(ctx))


def _ann(tx, enode, ip, t_ms, geo):
    return PeerAnnouncement(
        tx_hash=tx,
        peer_enode=enode,
        peer_ip=ip,
        received_at_ns=int(t_ms * 1_000_000),
        delta_ms=None,
        geo=geo,
    )


def _real_signed_bundle(content: bytes = b"hello world") -> tuple[CaptureBundle, bytes]:
    """Generate a CaptureBundle with a real ed25519 signature over a
    SHA-256 hash of `content`. Returns (bundle, content_hash). Used to
    test L1 signature_valid: True path."""
    import hashlib

    priv = Ed25519PrivateKey.generate()
    pub = priv.public_key()
    pub_bytes = pub.public_bytes(Encoding.Raw, PublicFormat.Raw)
    content_hash = hashlib.sha256(content).digest()
    signature = priv.sign(content_hash)
    bundle = CaptureBundle(
        content_hash=content_hash,
        public_key=pub_bytes,
        signature=signature,
    )
    return bundle, content_hash


# --------------------------------------------------------------------------
# /health
# --------------------------------------------------------------------------


def test_health_endpoint_returns_ok():
    ctx = _make_ctx()
    with _client(ctx) as client:
        resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["phase"] == "1"
    assert body["listener_id"] == "test-listener"


# --------------------------------------------------------------------------
# /report — input validation
# --------------------------------------------------------------------------


def test_report_400_on_missing_0x_prefix():
    ctx = _make_ctx()
    with _client(ctx) as client:
        resp = client.get("/report/" + "ab" * 32)  # no 0x prefix
    assert resp.status_code == 400
    assert "0x-prefixed" in resp.json()["detail"]


def test_report_400_on_wrong_length():
    ctx = _make_ctx()
    with _client(ctx) as client:
        resp = client.get("/report/0xabcd")
    assert resp.status_code == 400
    assert "32-byte hex" in resp.json()["detail"]


def test_report_400_on_non_hex_chars():
    ctx = _make_ctx()
    bad = "0x" + "z" * 64
    with _client(ctx) as client:
        resp = client.get("/report/" + bad)
    assert resp.status_code == 400
    assert "non-hex" in resp.json()["detail"]


def test_report_404_on_unseen_tx():
    ctx = _make_ctx()
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    assert resp.status_code == 404
    assert TX_HASH.lower() in resp.json()["detail"]


def test_report_normalizes_uppercase_tx_hash():
    """Mixed-case input should normalize to lowercase in the response."""
    ctx = _make_ctx()
    bundle, _ = _real_signed_bundle()
    upper_tx = "0x" + "AB" * 32
    ctx.ledger.upsert_bundle(upper_tx.lower(), bundle, first_seen_at_ns=100)
    with _client(ctx) as client:
        resp = client.get(f"/report/{upper_tx}")
    assert resp.status_code == 200
    assert resp.json()["tx_hash"] == upper_tx.lower()


# --------------------------------------------------------------------------
# /report — Layer 1 (signature)
# --------------------------------------------------------------------------


def test_report_layer1_valid_for_real_signed_bundle():
    ctx = _make_ctx()
    bundle, _ = _real_signed_bundle()
    ctx.ledger.upsert_bundle(TX_HASH, bundle, first_seen_at_ns=100)
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["layer1_signature_valid"] is True


def test_report_layer1_invalid_for_random_bytes_bundle():
    """Bundle with arbitrary bytes (not a real signature) must fail L1."""
    ctx = _make_ctx()
    fake_bundle = CaptureBundle(
        content_hash=b"\x11" * 32,
        public_key=b"\x22" * 32,
        signature=b"\x33" * 64,
    )
    ctx.ledger.upsert_bundle(TX_HASH, fake_bundle, first_seen_at_ns=100)
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    assert resp.status_code == 200
    assert resp.json()["layer1_signature_valid"] is False


def test_report_layer1_false_when_no_bundle_but_announcements_exist():
    """If we somehow have peer announcements but no parsed bundle, L1
    cannot be valid."""
    ctx = _make_ctx()
    ctx.ledger.add(_ann(TX_HASH, "remote-enode", "5.6.7.8", 0, FRANKFURT))
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    assert resp.status_code == 200
    assert resp.json()["layer1_signature_valid"] is False


# --------------------------------------------------------------------------
# /report — Layer 2 (chain timestamp)
# --------------------------------------------------------------------------


def test_report_layer2_pending_when_no_block_ref():
    ctx = _make_ctx()
    bundle, _ = _real_signed_bundle()
    ctx.ledger.upsert_bundle(TX_HASH, bundle, first_seen_at_ns=100)
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    body = resp.json()
    assert body["layer2_block_number"] is None
    assert body["layer2_block_timestamp"] is None


def test_report_layer2_populated_after_block_ref_update():
    ctx = _make_ctx()
    bundle, _ = _real_signed_bundle()
    ctx.ledger.upsert_bundle(TX_HASH, bundle, first_seen_at_ns=100)
    ctx.ledger.update_block_ref(
        TX_HASH, BlockRef(number=42, timestamp_unix=1700000000)
    )
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    body = resp.json()
    assert body["layer2_block_number"] == 42
    assert body["layer2_block_timestamp"] == 1700000000


# --------------------------------------------------------------------------
# /report — Layer 3 (geographic cluster)
# --------------------------------------------------------------------------


def test_report_layer3_high_confidence_nyc_metro_cluster():
    """5 NJ/NYC/PHL/BOS-area peers, none of them the listener's own
    enode → high confidence, no self-loop."""
    ctx = _make_ctx()
    bundle, _ = _real_signed_bundle()
    ctx.ledger.upsert_bundle(TX_HASH, bundle, first_seen_at_ns=0)
    for i, geo in enumerate([CLIFTON, MANHATTAN, NEWARK, PHILADELPHIA, BOSTON]):
        ctx.ledger.add(
            _ann(TX_HASH, f"remote-{i}", f"10.0.0.{i + 1}", 100 * i, geo)
        )
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    body = resp.json()
    assert body["layer3_first_hop_count"] == 5
    assert body["layer3_confidence"] == "high"
    assert body["layer3_self_loop_detected"] is False
    # Centroid should be in the NJ/NYC area
    assert 39.5 < body["layer3_centroid"]["lat"] < 43.0
    assert -77.0 < body["layer3_centroid"]["lon"] < -71.0
    assert body["layer3_spread_km"] < 500


def test_report_layer3_low_confidence_global_spread():
    ctx = _make_ctx()
    for i, geo in enumerate([HELSINKI, SINGAPORE, SFO]):
        ctx.ledger.add(_ann(TX_HASH, f"remote-{i}", f"5.6.7.{i + 1}", 100 * i, geo))
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    body = resp.json()
    assert body["layer3_first_hop_count"] == 3
    assert body["layer3_confidence"] == "low"
    assert body["layer3_spread_km"] > 1500


def test_report_layer3_self_loop_overrides_high_to_unknown():
    """5 NJ peers BUT the first announcement is from the listener's own
    enode → self_loop_detected=True, confidence forced to unknown."""
    ctx = _make_ctx()
    # Listener observes itself first
    ctx.ledger.add(
        _ann(TX_HASH, LISTENER_ENODE, "127.0.0.1", 0, CLIFTON)
    )
    # Then 4 remote peers in NJ metro
    for i, geo in enumerate([MANHATTAN, NEWARK, PHILADELPHIA, BOSTON]):
        ctx.ledger.add(
            _ann(TX_HASH, f"remote-{i}", f"10.0.0.{i + 1}", 50 + 100 * i, geo)
        )
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    body = resp.json()
    assert body["layer3_self_loop_detected"] is True
    assert body["layer3_confidence"] == "unknown"


def test_report_layer3_no_announcements_returns_unknown():
    """Bundle exists but no peer announcements → layer3 unknown, count 0."""
    ctx = _make_ctx()
    bundle, _ = _real_signed_bundle()
    ctx.ledger.upsert_bundle(TX_HASH, bundle, first_seen_at_ns=100)
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    body = resp.json()
    assert body["layer3_first_hop_count"] == 0
    assert body["layer3_confidence"] == "unknown"
    assert body["layer3_centroid"] is None
    assert body["layer3_spread_km"] is None


def test_report_raw_announcements_excludes_outside_window():
    """First-hop windowing should propagate to raw_announcements — peers
    arriving > window_ms after the first should NOT appear in the
    response."""
    ctx = _make_ctx(window_ms=500)
    ctx.ledger.add(_ann(TX_HASH, "p1", "5.6.7.1", 0, FRANKFURT))
    ctx.ledger.add(_ann(TX_HASH, "p2", "5.6.7.2", 200, HELSINKI))
    ctx.ledger.add(_ann(TX_HASH, "p3", "5.6.7.3", 800, SFO))  # outside window
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    body = resp.json()
    assert body["layer3_first_hop_count"] == 2
    enodes = {a["peer_enode"] for a in body["raw_announcements"]}
    assert enodes == {"p1", "p2"}


def test_report_raw_announcements_have_delta_ms_set():
    ctx = _make_ctx()
    ctx.ledger.add(_ann(TX_HASH, "p1", "5.6.7.1", 0, FRANKFURT))
    ctx.ledger.add(_ann(TX_HASH, "p2", "5.6.7.2", 250, HELSINKI))
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    body = resp.json()
    by_enode = {a["peer_enode"]: a for a in body["raw_announcements"]}
    assert by_enode["p1"]["delta_ms"] == 0.0
    assert by_enode["p2"]["delta_ms"] == 250.0


# --------------------------------------------------------------------------
# /report — caveats + listener metadata
# --------------------------------------------------------------------------


def test_report_caveats_always_includes_capture_vs_broadcast():
    ctx = _make_ctx()
    bundle, _ = _real_signed_bundle()
    ctx.ledger.upsert_bundle(TX_HASH, bundle, first_seen_at_ns=100)
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    body = resp.json()
    assert CAVEAT_CAPTURE_VS_BROADCAST in body["caveats"]


def test_report_caveats_omits_self_loop_when_not_detected():
    ctx = _make_ctx()
    bundle, _ = _real_signed_bundle()
    ctx.ledger.upsert_bundle(TX_HASH, bundle, first_seen_at_ns=100)
    ctx.ledger.add(_ann(TX_HASH, "remote-enode", "5.6.7.8", 0, FRANKFURT))
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    body = resp.json()
    assert CAVEAT_SELF_LOOP not in body["caveats"]
    assert CAVEAT_CAPTURE_VS_BROADCAST in body["caveats"]


def test_report_caveats_includes_self_loop_when_detected():
    ctx = _make_ctx()
    ctx.ledger.add(_ann(TX_HASH, LISTENER_ENODE, "127.0.0.1", 0, CLIFTON))
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    body = resp.json()
    assert CAVEAT_SELF_LOOP in body["caveats"]
    assert CAVEAT_CAPTURE_VS_BROADCAST in body["caveats"]


def test_report_listener_metadata_present():
    ctx = _make_ctx(listener_id="hetzner-fra1", listener_geo=FRANKFURT)
    bundle, _ = _real_signed_bundle()
    ctx.ledger.upsert_bundle(TX_HASH, bundle, first_seen_at_ns=100)
    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    body = resp.json()
    assert body["listener_id"] == "hetzner-fra1"
    assert body["listener_geo"]["lat"] == pytest.approx(FRANKFURT.lat)
    assert body["listener_geo"]["lon"] == pytest.approx(FRANKFURT.lon)
    assert body["listener_geo"]["country"] == "DE"


def test_report_response_shape_full_happy_path():
    """End-to-end: bundle + block_ref + 5-peer NJ cluster.
    Asserts the FULL response shape with all layers populated."""
    ctx = _make_ctx()
    bundle, _ = _real_signed_bundle()
    ctx.ledger.upsert_bundle(TX_HASH, bundle, first_seen_at_ns=0)
    ctx.ledger.update_block_ref(
        TX_HASH, BlockRef(number=1234, timestamp_unix=1700000000)
    )
    for i, geo in enumerate([CLIFTON, MANHATTAN, NEWARK, PHILADELPHIA, BOSTON]):
        ctx.ledger.add(_ann(TX_HASH, f"p{i}", f"10.0.0.{i+1}", 100 * i, geo))

    with _client(ctx) as client:
        resp = client.get(f"/report/{TX_HASH}")
    assert resp.status_code == 200
    body = resp.json()

    # Top-level keys
    assert set(body.keys()) == {
        "tx_hash",
        "layer1_signature_valid",
        "layer2_block_number",
        "layer2_block_timestamp",
        "layer3_first_hop_count",
        "layer3_centroid",
        "layer3_spread_km",
        "layer3_confidence",
        "layer3_self_loop_detected",
        "raw_announcements",
        "listener_id",
        "listener_geo",
        "caveats",
    }

    # Each layer populated as expected
    assert body["tx_hash"] == TX_HASH.lower()
    assert body["layer1_signature_valid"] is True
    assert body["layer2_block_number"] == 1234
    assert body["layer2_block_timestamp"] == 1700000000
    assert body["layer3_first_hop_count"] == 5
    assert body["layer3_confidence"] == "high"
    assert body["layer3_self_loop_detected"] is False
    assert len(body["raw_announcements"]) == 5
    assert body["listener_id"] == "test-listener"
    assert len(body["caveats"]) == 1  # only capture-vs-broadcast (no self-loop)
