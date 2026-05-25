"""Unit tests for listener.db — SqliteLedger persistence layer.

These tests use `:memory:` SQLite databases so they're fast and isolated.
The only tests that touch the filesystem are the file-mode roundtrip tests
near the bottom, which use pytest's tmp_path fixture.

Run from the listener/ directory:
    pytest tests/test_db.py -v
"""
from __future__ import annotations

import sqlite3

import pytest

from listener.db import (
    DEFAULT_DB_PATH,
    SqliteLedger,
    init_schema,
    open_ledger,
)
from listener.filter import CaptureBundle
from listener.geoip import GeoPoint
from listener.node import BlockRef
from listener.peers import (
    AnnouncementLedger,
    PeerAnnouncement,
    cluster_centroid,
    first_hop_set,
)

# Realistic geographies (matching test_peers.py)
FRANKFURT = GeoPoint(50.11, 8.68, "DE", "Frankfurt")
HELSINKI = GeoPoint(60.17, 24.94, "FI", "Helsinki")
CLIFTON = GeoPoint(40.86, -74.16, "US", "Clifton")
SINGAPORE = GeoPoint(1.35, 103.82, "SG", "Singapore")

MS = 1_000_000


def _ann(tx, enode, ip, t_ms, geo):
    return PeerAnnouncement(
        tx_hash=tx,
        peer_enode=enode,
        peer_ip=ip,
        received_at_ns=int(t_ms * MS),
        delta_ms=None,
        geo=geo,
    )


def _bundle(prefix: int = 0xAA) -> CaptureBundle:
    return CaptureBundle(
        content_hash=bytes([prefix]) * 32,
        public_key=bytes([prefix + 1]) * 32,
        signature=bytes([prefix + 2]) * 64,
    )


# --------------------------------------------------------------------------
# Schema + connection
# --------------------------------------------------------------------------


def test_schema_creates_two_tables_with_in_memory_db():
    ledger = SqliteLedger(":memory:")
    cursor = ledger._conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    )
    names = [r["name"] for r in cursor.fetchall()]
    assert "peer_announcements" in names
    assert "tx_bundles" in names


def test_schema_creates_index_on_tx_hash():
    ledger = SqliteLedger(":memory:")
    cursor = ledger._conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='peer_announcements'"
    )
    names = [r["name"] for r in cursor.fetchall()]
    assert "idx_peer_announcements_tx" in names


def test_schema_creation_is_idempotent():
    """Re-opening the same DB path should not fail; schema CREATEs use
    IF NOT EXISTS."""
    ledger1 = SqliteLedger(":memory:")
    ledger1.add(_ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT))
    ledger1.close()
    # Different in-memory connection wouldn't share data, so we only test
    # the schema creation doesn't error on second open. File-based test
    # below covers persistence.
    ledger2 = SqliteLedger(":memory:")
    assert ledger2.all_tx_hashes() == []  # fresh in-memory


def test_init_schema_free_function_creates_tables(tmp_path):
    db_path = tmp_path / "test.db"
    init_schema(db_path)
    # Open raw connection and verify tables exist
    raw = sqlite3.connect(str(db_path))
    raw.row_factory = sqlite3.Row
    rows = raw.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()
    names = [r["name"] for r in rows]
    raw.close()
    assert "peer_announcements" in names
    assert "tx_bundles" in names


# --------------------------------------------------------------------------
# Announcement insert + read
# --------------------------------------------------------------------------


def test_add_and_for_tx_roundtrip():
    ledger = SqliteLedger(":memory:")
    ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT))
    ledger.add(_ann("0xtx1", "enodeB", "1.1.1.2", 100, HELSINKI))
    rows = ledger.for_tx("0xtx1")
    assert len(rows) == 2
    enodes = {r.peer_enode for r in rows}
    assert enodes == {"enodeA", "enodeB"}


def test_for_tx_returns_in_arrival_order():
    ledger = SqliteLedger(":memory:")
    ledger.add(_ann("0xtx1", "enodeC", "1.1.1.3", 480, HELSINKI))
    ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT))
    ledger.add(_ann("0xtx1", "enodeB", "1.1.1.2", 120, CLIFTON))
    rows = ledger.for_tx("0xtx1")
    assert [r.peer_enode for r in rows] == ["enodeA", "enodeB", "enodeC"]


def test_for_tx_unknown_returns_empty_list():
    ledger = SqliteLedger(":memory:")
    assert ledger.for_tx("0xnope") == []


def test_geo_roundtrips_correctly():
    ledger = SqliteLedger(":memory:")
    ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT))
    rows = ledger.for_tx("0xtx1")
    assert len(rows) == 1
    geo = rows[0].geo
    assert geo is not None
    assert geo.lat == pytest.approx(FRANKFURT.lat)
    assert geo.lon == pytest.approx(FRANKFURT.lon)
    assert geo.country == FRANKFURT.country
    assert geo.city == FRANKFURT.city


def test_none_geo_roundtrips_as_none():
    ledger = SqliteLedger(":memory:")
    ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 0, None))
    rows = ledger.for_tx("0xtx1")
    assert rows[0].geo is None


# --------------------------------------------------------------------------
# Idempotency / "keep earliest" semantics
# --------------------------------------------------------------------------


def test_re_add_same_peer_with_later_timestamp_is_noop():
    ledger = SqliteLedger(":memory:")
    ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 100, FRANKFURT))
    ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 200, FRANKFURT))  # later
    rows = ledger.for_tx("0xtx1")
    assert len(rows) == 1
    assert rows[0].received_at_ns == 100 * MS


def test_re_add_same_peer_with_earlier_timestamp_updates():
    ledger = SqliteLedger(":memory:")
    ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 100, FRANKFURT))
    ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 50, FRANKFURT))  # earlier
    rows = ledger.for_tx("0xtx1")
    assert len(rows) == 1
    assert rows[0].received_at_ns == 50 * MS


def test_idempotent_under_repeated_inserts_same_timestamp():
    ledger = SqliteLedger(":memory:")
    for _ in range(10):
        ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 100, FRANKFURT))
    rows = ledger.for_tx("0xtx1")
    assert len(rows) == 1


def test_separate_txs_isolated():
    ledger = SqliteLedger(":memory:")
    ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT))
    ledger.add(_ann("0xtx2", "enodeA", "1.1.1.1", 0, HELSINKI))
    assert len(ledger.for_tx("0xtx1")) == 1
    assert len(ledger.for_tx("0xtx2")) == 1
    assert set(ledger.all_tx_hashes()) == {"0xtx1", "0xtx2"}


def test_clear_drops_all_data():
    ledger = SqliteLedger(":memory:")
    ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT))
    ledger.upsert_bundle("0xtx1", _bundle(), first_seen_at_ns=0)
    ledger.clear()
    assert ledger.all_tx_hashes() == []
    assert ledger.get_bundle("0xtx1") is None


# --------------------------------------------------------------------------
# Drop-in compatibility with peers.AnnouncementLedger
# --------------------------------------------------------------------------


def test_sqlite_ledger_matches_in_memory_ledger_behavior():
    """The two ledgers should produce the same for_tx() result given the
    same sequence of add() calls. This is the contract that lets api.py
    swap one for the other depending on environment."""
    inputs = [
        _ann("0xtx1", "enodeA", "1.1.1.1", 100, FRANKFURT),
        _ann("0xtx1", "enodeA", "1.1.1.1", 50, FRANKFURT),    # earlier — wins
        _ann("0xtx1", "enodeB", "1.1.1.2", 200, HELSINKI),
        _ann("0xtx1", "enodeC", "1.1.1.3", 300, CLIFTON),
        _ann("0xtx1", "enodeC", "1.1.1.3", 400, CLIFTON),     # later — ignored
    ]

    inmem = AnnouncementLedger()
    sqlite_ = SqliteLedger(":memory:")
    for ann in inputs:
        inmem.add(ann)
        sqlite_.add(ann)

    inmem_set = {(a.peer_enode, a.received_at_ns) for a in inmem.for_tx("0xtx1")}
    sqlite_set = {(a.peer_enode, a.received_at_ns) for a in sqlite_.for_tx("0xtx1")}
    assert inmem_set == sqlite_set
    assert sqlite_set == {
        ("enodeA", 50 * MS),
        ("enodeB", 200 * MS),
        ("enodeC", 300 * MS),
    }


def test_sqlite_ledger_feeds_into_first_hop_set():
    """The whole pipeline: insert announcements via SqliteLedger, fetch
    via for_tx(), pass through peers.first_hop_set, get a Cluster from
    peers.cluster_centroid. Validates that the persistence layer doesn't
    break the cluster math."""
    ledger = SqliteLedger(":memory:")
    ledger.add(_ann("0xtx", "enodeA", "1.1.1.1", 0, FRANKFURT))
    ledger.add(_ann("0xtx", "enodeB", "1.1.1.2", 100, HELSINKI))
    ledger.add(_ann("0xtx", "enodeC", "1.1.1.3", 200, CLIFTON))
    ledger.add(_ann("0xtx", "enodeD", "1.1.1.4", 800, SINGAPORE))  # outside window

    fh = first_hop_set(ledger.for_tx("0xtx"), window_ms=500)
    assert len(fh) == 3
    cluster = cluster_centroid(fh)
    assert cluster is not None
    assert cluster.first_hop_count == 3


# --------------------------------------------------------------------------
# Bundle ops
# --------------------------------------------------------------------------


def test_upsert_and_get_bundle():
    ledger = SqliteLedger(":memory:")
    bundle = _bundle()
    ledger.upsert_bundle("0xtx1", bundle, first_seen_at_ns=12345)
    fetched = ledger.get_bundle("0xtx1")
    assert fetched is not None
    assert fetched.content_hash == bundle.content_hash
    assert fetched.public_key == bundle.public_key
    assert fetched.signature == bundle.signature


def test_get_bundle_unknown_returns_none():
    ledger = SqliteLedger(":memory:")
    assert ledger.get_bundle("0xnope") is None


def test_upsert_bundle_first_writer_wins():
    """Subsequent upserts for the same tx_hash should NOT overwrite. The
    bundle bytes are derived from the first calldata observation; later
    observations carry the same bytes."""
    ledger = SqliteLedger(":memory:")
    first = _bundle(prefix=0xAA)
    second = _bundle(prefix=0xBB)  # different bytes; should be ignored
    ledger.upsert_bundle("0xtx1", first, first_seen_at_ns=100)
    ledger.upsert_bundle("0xtx1", second, first_seen_at_ns=200)
    fetched = ledger.get_bundle("0xtx1")
    assert fetched is not None
    assert fetched.content_hash == first.content_hash


# --------------------------------------------------------------------------
# Block ref ops
# --------------------------------------------------------------------------


def test_block_ref_starts_none_after_bundle_upsert():
    ledger = SqliteLedger(":memory:")
    ledger.upsert_bundle("0xtx1", _bundle(), first_seen_at_ns=100)
    assert ledger.get_block_ref("0xtx1") is None


def test_update_block_ref_then_read():
    ledger = SqliteLedger(":memory:")
    ledger.upsert_bundle("0xtx1", _bundle(), first_seen_at_ns=100)
    ledger.update_block_ref("0xtx1", BlockRef(number=1234, timestamp_unix=1700000000))
    block_ref = ledger.get_block_ref("0xtx1")
    assert block_ref is not None
    assert block_ref.number == 1234
    assert block_ref.timestamp_unix == 1700000000


def test_update_block_ref_without_bundle_is_noop():
    """If we receive a block ref before parsing the calldata (unlikely
    but legal), the UPDATE should silently affect zero rows. We don't
    auto-create a tx_bundles row from just a block ref."""
    ledger = SqliteLedger(":memory:")
    ledger.update_block_ref("0xtx1", BlockRef(number=1, timestamp_unix=1))
    assert ledger.get_block_ref("0xtx1") is None


def test_get_block_ref_unknown_tx_returns_none():
    ledger = SqliteLedger(":memory:")
    assert ledger.get_block_ref("0xnope") is None


# --------------------------------------------------------------------------
# File-based persistence (tmp_path)
# --------------------------------------------------------------------------


def test_data_persists_across_connections(tmp_path):
    db_path = tmp_path / "persist.db"
    with open_ledger(db_path) as ledger:
        ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT))
        ledger.upsert_bundle("0xtx1", _bundle(), first_seen_at_ns=100)
        ledger.update_block_ref("0xtx1", BlockRef(number=42, timestamp_unix=1700))
    # Connection closed; reopen and verify
    with open_ledger(db_path) as ledger2:
        rows = ledger2.for_tx("0xtx1")
        assert len(rows) == 1
        assert ledger2.get_bundle("0xtx1") is not None
        block_ref = ledger2.get_block_ref("0xtx1")
        assert block_ref is not None
        assert block_ref.number == 42


def test_wal_mode_enabled_for_file_db(tmp_path):
    """Verifies WAL is set on file-backed DBs (omitted for :memory:)."""
    db_path = tmp_path / "wal.db"
    ledger = SqliteLedger(db_path)
    mode = ledger._conn.execute("PRAGMA journal_mode").fetchone()[0]
    ledger.close()
    assert mode.lower() == "wal"


# --------------------------------------------------------------------------
# Context manager
# --------------------------------------------------------------------------


def test_open_ledger_context_manager_closes_connection():
    with open_ledger(":memory:") as ledger:
        ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT))
    # After exit, _conn should be closed; using it raises
    with pytest.raises(sqlite3.ProgrammingError):
        ledger._conn.execute("SELECT 1")


def test_sqlite_ledger_as_context_manager():
    with SqliteLedger(":memory:") as ledger:
        ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT))
        assert len(ledger.for_tx("0xtx1")) == 1
    with pytest.raises(sqlite3.ProgrammingError):
        ledger._conn.execute("SELECT 1")


# --------------------------------------------------------------------------
# Sanity: DEFAULT_DB_PATH is reachable as a value (not just used)
# --------------------------------------------------------------------------


def test_default_db_path_is_pathlib_path():
    from pathlib import Path

    assert isinstance(DEFAULT_DB_PATH, Path)
    assert DEFAULT_DB_PATH.name == "media-auth.db"
