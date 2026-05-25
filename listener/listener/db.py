"""db.py — SQLite-backed persistence for peer announcements and tx bundles.

The SqliteLedger class is a drop-in replacement for peers.AnnouncementLedger
with the same add() / for_tx() / all_tx_hashes() / clear() interface, plus
extra methods for bundle and block-ref persistence (which the in-memory
ledger doesn't need but the production listener does).

See docs/prototype-scope-v1.md §1 (file tree), §2 (Listener > db).
Build step S8 (paired with filter.py — already done).

================================================================================
SCHEMA: two tables, intentionally NORMALIZED — reasoning
================================================================================

We have:

    peer_announcements    one row per (tx, peer) observation
    tx_bundles            one row per broadcast (the parsed CaptureBundle
                          + chain timestamp once the tx is mined)

The obvious "shorter" alternative — one denormalized table where each
peer_announcement row also carries the bundle bytes and block info — is
WORSE here, for five reasons:

1. CARDINALITY MISMATCH.
   Each tx generates 5-50 peer announcements (more on a real network).
   The CaptureBundle (133 bytes: hash + pubkey + sig) is per-broadcast,
   not per-observation. Storing it on every announcement row wastes
   ~10x the storage and forces every announcement insert to either
   re-write the bundle bytes or look them up from a previous row.

2. WRITE-PATH SEPARATION.
   Announcements arrive via peer gossip (high write rate, append-only).
   Bundles are derived from calldata via filter.parse_bundle (one parse
   per tx, ever). Block refs land asynchronously when the tx is mined
   (one update per tx). These three streams have different cadences and
   different failure modes; coupling them on the write path means a
   parse failure can block announcement persistence.

3. IDEMPOTENCY LIVES NATURALLY IN peer_announcements.
   PRIMARY KEY (tx_hash, peer_enode) gives us exactly the dedup rule
   from peers.AnnouncementLedger: same peer announcing the same tx
   twice resolves to one row. The "keep earliest" rule is an ON CONFLICT
   clause (see add() below). In a denormalized table this rule has to
   reach across bundle and block fields too — far messier.

4. RE-TUNING IS FREE.
   Phase 1's threshold work (HIGH_MIN_PEERS, HIGH_MAX_SPREAD_KM, etc.)
   needs to re-run the cluster math over a fixed observation set with
   different threshold constants. Because peer_announcements is the
   ground-truth observation log and the cluster math is a pure function
   over it (peers.cluster_centroid + peers.confidence_label), tuning is
   "edit constants in peers.py, re-query, re-compute." No data
   migration. The denormalized version would conflate observation with
   derivation and lose this property.

5. THE EXPERIMENT IS AUDITABLE.
   tools/measure_centroid_accuracy.py and tools/peer_dominance.py read
   peer_announcements directly. The "what we observed" is separable from
   "what we concluded." That separation IS the integrity check: a
   reviewer can re-derive every confidence label from the raw rows.

We deliberately do NOT add a third table for "computed cluster summary"
caching the centroid/spread/confidence per tx. Those are cheap to
compute (haversine over <50 peers, sub-millisecond), and caching invites
staleness when thresholds change. The api.py /report endpoint computes
on each request. If profiling later shows compute time dominating,
adding the cache table is a small follow-up.

We also do NOT include the `peer_directory` table from the original stub
(an enode→last-IP cache). It's an optimization for live peer attribution
and not core to the math; can be added if observed lookup latency bites.
The `runs` table from the original stub is also out of scope here —
experiment metadata (publisher_truth_lat/lon, run_id, etc.) is written
by tools/ scripts to runs.jsonl per docs/prototype-scope-v1.md §5. If
we later want SQL queries over runs, adding a runs table is a small
migration.

================================================================================
"KEEP EARLIEST" UPSERT vs the stub's "store every observation"
================================================================================

Original stub used PRIMARY KEY (tx_hash, peer_enode, received_at_ns) so
the SAME peer could appear MULTIPLE TIMES with different timestamps. We
collapse to (tx_hash, peer_enode) and keep the EARLIEST observation per
peer. Reasoning:

  - peers.AnnouncementLedger already collapses to one-per-peer at the
    in-memory layer. SqliteLedger should match its semantics so the two
    are interchangeable for tests and the mock listener.
  - Re-announcements of the same tx by the same peer are noise from the
    geography-signal perspective. The first observation is what carries
    the propagation-time information.
  - If we ever DID want to look at re-announcement patterns (e.g., to
    detect peer churn), we'd add a separate `peer_reannouncements` table
    rather than re-purposing the primary observation table.

================================================================================
ASYNC NOTE
================================================================================

sqlite3 is synchronous. The production listener's async event loop calls
SqliteLedger from within `await` paths, which technically blocks the
loop. At Phase 1 volumes (~10s of writes/sec peak) this is a non-issue;
SQLite write latency is sub-millisecond on local SSD. If volume grows or
the listener serves many concurrent /report queries, swap to aiosqlite
(same SQL, async wrappers). Documented here so future-me doesn't agonize
over it.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional, Union

from .filter import CaptureBundle
from .geoip import GeoPoint
from .node import BlockRef
from .peers import PeerAnnouncement


# Default DB location; env var or constructor arg overrides for tests + mock.
DEFAULT_DB_PATH = Path(__file__).parent.parent / "media-auth.db"


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS peer_announcements (
    tx_hash         TEXT NOT NULL,
    peer_enode      TEXT NOT NULL,
    peer_ip         TEXT NOT NULL DEFAULT '',
    received_at_ns  INTEGER NOT NULL,
    geo_lat         REAL,
    geo_lon         REAL,
    geo_country     TEXT,
    geo_city        TEXT,
    PRIMARY KEY (tx_hash, peer_enode)
);

CREATE INDEX IF NOT EXISTS idx_peer_announcements_tx
    ON peer_announcements (tx_hash);

CREATE TABLE IF NOT EXISTS tx_bundles (
    tx_hash               TEXT PRIMARY KEY,
    content_hash          BLOB NOT NULL,    -- 32 bytes
    public_key            BLOB NOT NULL,    -- 32 bytes
    signature             BLOB NOT NULL,    -- 64 bytes
    block_number          INTEGER,          -- NULL until mined
    block_timestamp_unix  INTEGER,          -- NULL until mined
    first_seen_at_ns      INTEGER NOT NULL
);
"""

# Idempotent announcement insert: keep the EARLIEST received_at_ns per
# (tx_hash, peer_enode). If a later observation arrives for the same peer
# (happens routinely in real gossip — the peer re-announces), we ignore
# it. If somehow an EARLIER timestamp arrives later, we update.
_INSERT_ANNOUNCEMENT_SQL = """
INSERT INTO peer_announcements (
    tx_hash, peer_enode, peer_ip, received_at_ns,
    geo_lat, geo_lon, geo_country, geo_city
) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(tx_hash, peer_enode) DO UPDATE SET
    received_at_ns = excluded.received_at_ns,
    peer_ip        = excluded.peer_ip,
    geo_lat        = excluded.geo_lat,
    geo_lon        = excluded.geo_lon,
    geo_country    = excluded.geo_country,
    geo_city       = excluded.geo_city
WHERE excluded.received_at_ns < peer_announcements.received_at_ns;
"""

# Bundle insert is "first writer wins": once we've parsed and stored the
# bundle for a tx, the bytes don't change. Subsequent observations of the
# same tx_hash should not overwrite.
_INSERT_BUNDLE_SQL = """
INSERT INTO tx_bundles (
    tx_hash, content_hash, public_key, signature, first_seen_at_ns
) VALUES (?, ?, ?, ?, ?)
ON CONFLICT(tx_hash) DO NOTHING;
"""

# Block ref update lands when the tx mines into a block. Idempotent;
# repeating the same update is fine.
_UPDATE_BLOCK_REF_SQL = """
UPDATE tx_bundles
SET block_number = ?, block_timestamp_unix = ?
WHERE tx_hash = ?;
"""


def _connect(path: Union[str, Path]) -> sqlite3.Connection:
    """Open (and initialize) a SQLite connection with WAL mode and the
    standard pragmas for our workload.

    `:memory:` is honored as-is — it produces an isolated in-memory DB,
    used by tests.
    """
    is_memory = str(path) == ":memory:"
    conn = sqlite3.connect(
        str(path),
        isolation_level=None,        # autocommit; we manage transactions explicitly
        check_same_thread=False,     # allow async event-loop reuse
    )
    conn.row_factory = sqlite3.Row

    # Pragmas. WAL doesn't apply to :memory: but setting it is harmless.
    if not is_memory:
        conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.executescript(SCHEMA_SQL)
    return conn


# --------------------------------------------------------------------------
# SqliteLedger — drop-in for peers.AnnouncementLedger plus bundle/block ops
# --------------------------------------------------------------------------


class SqliteLedger:
    """Persistent ledger backed by SQLite.

    API parity with peers.AnnouncementLedger for announcement ops:
        add(ann), for_tx(tx_hash), all_tx_hashes(), clear()

    Plus production-only ops the in-memory ledger doesn't need:
        upsert_bundle(tx_hash, bundle, first_seen_at_ns)
        get_bundle(tx_hash) -> CaptureBundle | None
        update_block_ref(tx_hash, block_ref)
        get_block_ref(tx_hash) -> BlockRef | None

    Connection lifecycle: open in __init__, close via close() or context
    manager. Single connection per ledger; safe for the async listener's
    single event-loop thread plus a few read-side callers.
    """

    def __init__(self, path: Union[str, Path] = ":memory:") -> None:
        self._conn = _connect(path)

    # ----- announcement ops -----

    def add(self, ann: PeerAnnouncement) -> None:
        """Idempotent insert. If a row with this (tx_hash, peer_enode)
        exists, only update when the incoming received_at_ns is smaller
        (keeping the earliest observation per peer)."""
        if ann.geo is not None:
            geo_lat: Optional[float] = ann.geo.lat
            geo_lon: Optional[float] = ann.geo.lon
            geo_country: Optional[str] = ann.geo.country
            geo_city: Optional[str] = ann.geo.city
        else:
            geo_lat = geo_lon = None
            geo_country = geo_city = None

        self._conn.execute(
            _INSERT_ANNOUNCEMENT_SQL,
            (
                ann.tx_hash,
                ann.peer_enode,
                ann.peer_ip,
                ann.received_at_ns,
                geo_lat,
                geo_lon,
                geo_country,
                geo_city,
            ),
        )

    def for_tx(self, tx_hash: str) -> list[PeerAnnouncement]:
        """All announcements for a tx, in arrival-time order. delta_ms
        is left None — peers.first_hop_set fills it in on the returned
        copies it produces."""
        rows = self._conn.execute(
            """
            SELECT tx_hash, peer_enode, peer_ip, received_at_ns,
                   geo_lat, geo_lon, geo_country, geo_city
              FROM peer_announcements
             WHERE tx_hash = ?
             ORDER BY received_at_ns ASC
            """,
            (tx_hash,),
        ).fetchall()
        return [_row_to_announcement(r) for r in rows]

    def all_tx_hashes(self) -> list[str]:
        rows = self._conn.execute(
            "SELECT DISTINCT tx_hash FROM peer_announcements"
        ).fetchall()
        return [r["tx_hash"] for r in rows]

    def clear(self) -> None:
        """Drop all rows. Tests use this; production should not."""
        self._conn.execute("DELETE FROM peer_announcements")
        self._conn.execute("DELETE FROM tx_bundles")

    # ----- bundle ops -----

    def upsert_bundle(
        self,
        tx_hash: str,
        bundle: CaptureBundle,
        first_seen_at_ns: int,
    ) -> None:
        """First writer wins. Subsequent calls for the same tx_hash are
        no-ops; the bundle bytes don't change once we've parsed them."""
        self._conn.execute(
            _INSERT_BUNDLE_SQL,
            (
                tx_hash,
                bundle.content_hash,
                bundle.public_key,
                bundle.signature,
                first_seen_at_ns,
            ),
        )

    def get_bundle(self, tx_hash: str) -> Optional[CaptureBundle]:
        row = self._conn.execute(
            "SELECT content_hash, public_key, signature FROM tx_bundles WHERE tx_hash = ?",
            (tx_hash,),
        ).fetchone()
        if row is None:
            return None
        return CaptureBundle(
            content_hash=bytes(row["content_hash"]),
            public_key=bytes(row["public_key"]),
            signature=bytes(row["signature"]),
        )

    # ----- block ref ops -----

    def update_block_ref(self, tx_hash: str, block_ref: BlockRef) -> None:
        """Set block_number + block_timestamp on the bundle row. No-op if
        the bundle row doesn't exist (the announcement may have arrived
        before the calldata was parsed)."""
        self._conn.execute(
            _UPDATE_BLOCK_REF_SQL,
            (block_ref.number, block_ref.timestamp_unix, tx_hash),
        )

    def get_block_ref(self, tx_hash: str) -> Optional[BlockRef]:
        row = self._conn.execute(
            """
            SELECT block_number, block_timestamp_unix
              FROM tx_bundles
             WHERE tx_hash = ?
            """,
            (tx_hash,),
        ).fetchone()
        if row is None:
            return None
        if row["block_number"] is None:
            return None
        return BlockRef(
            number=row["block_number"],
            timestamp_unix=row["block_timestamp_unix"],
        )

    # ----- connection lifecycle -----

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "SqliteLedger":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()


# --------------------------------------------------------------------------
# Row mappers
# --------------------------------------------------------------------------


def _row_to_announcement(row: sqlite3.Row) -> PeerAnnouncement:
    """Reconstruct a PeerAnnouncement from a peer_announcements row."""
    if row["geo_lat"] is not None and row["geo_lon"] is not None:
        geo: Optional[GeoPoint] = GeoPoint(
            lat=row["geo_lat"],
            lon=row["geo_lon"],
            country=row["geo_country"] or "",
            city=row["geo_city"],
        )
    else:
        geo = None
    return PeerAnnouncement(
        tx_hash=row["tx_hash"],
        peer_enode=row["peer_enode"],
        peer_ip=row["peer_ip"],
        received_at_ns=row["received_at_ns"],
        delta_ms=None,  # computed at read time by peers.first_hop_set
        geo=geo,
    )


# --------------------------------------------------------------------------
# Free functions — backward-compat with the original stub's API
# --------------------------------------------------------------------------


@contextmanager
def open_ledger(path: Union[str, Path] = ":memory:") -> Iterator[SqliteLedger]:
    """Context-managed SqliteLedger. Closes the connection on exit."""
    ledger = SqliteLedger(path)
    try:
        yield ledger
    finally:
        ledger.close()


def init_schema(path: Union[str, Path] = DEFAULT_DB_PATH) -> None:
    """Idempotent schema creation. Called from main.py at startup. Just
    opens and closes a connection — _connect() runs SCHEMA_SQL on every
    open, so the side effect is the schema-create."""
    SqliteLedger(path).close()


@contextmanager
def conn(path: Union[str, Path] = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    """Raw sqlite3.Connection context manager. Provided for code that
    wants to issue ad-hoc SQL (e.g., tools/ measurement scripts) without
    going through SqliteLedger. Schema is initialized on open."""
    c = _connect(path)
    try:
        yield c
    finally:
        c.close()
