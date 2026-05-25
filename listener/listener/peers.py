"""peers.py — Per-tx peer-announcement ledger and cluster math.

This is the geography core. It turns a stream of (peer, arrival_time, geo)
observations into a "first-hop set" and a cluster centroid + spread, and
labels the result with a confidence tier.

See docs/prototype-scope-v1.md §0.3, §2 (Listener > peers), §5 (pass/fail
criteria). Build step S9.

================================================================================
DESIGN: pure functions over lists, persistence elsewhere
================================================================================

peers.py is intentionally I/O-free. All functions take a list of
PeerAnnouncement and return a value. Persistence (write-on-arrival, query
by tx_hash) lives in db.py for production and in AnnouncementLedger here
for the hardhat mock + unit tests.

This makes the math debuggable on synthetic inputs before real Sepolia
data is available. The same pure functions run unchanged once db.py is
wired in: db.py.fetch_announcements(tx_hash) → peers.first_hop_set(...).

================================================================================
CONFIDENCE-LABEL THRESHOLDS — reasoning
================================================================================

The labels are the project's "what does this signal actually mean" claim.
Future-me reading this in 6 months should see why the numbers are what they
are, not just the numbers.

Two axes are scored: peer count (statistical confidence — is it more than
a fluke?) and cluster spread in km (resolution — how tightly do we know
where?). Both have to be good for "high"; one good is "medium"; any signal
at all is "low"; nothing is "unknown".

  HIGH:    ≥ 5 peers in first-hop set AND spread < 500 km
  MEDIUM:  ≥ 3 peers AND spread < 1500 km
  LOW:     ≥ 1 peer with geo
  UNKNOWN: 0 peers with geo, OR self-loop detected

Why 500 km for HIGH spread (city / metro scale):
  500 km is roughly the diameter of a major-metro region or a small country.
  Reference points:
    - NYC + Boston:                ~310 km
    - NYC + Philadelphia:          ~135 km
    - Boston + Philadelphia:       ~436 km   (so the NJ/NYC/PHL/BOS quad fits)
    - Frankfurt + Munich:          ~300 km
    - Frankfurt + Berlin:          ~430 km
    - Netherlands diameter:        ~300 km
    - Switzerland diameter:        ~350 km
  At < 500 km we can plausibly say "the publisher is in this metro region."
  Above 500 km the cluster crosses national or coastal-region boundaries and
  the claim weakens.

Why 1500 km for MEDIUM spread (country / region scale):
  Reference points:
    - Helsinki + Frankfurt:        ~1516 km
    - London + Berlin:             ~930 km
    - Madrid + Berlin:             ~1870 km   (just above MEDIUM cap)
    - NYC + Chicago:               ~1145 km
    - SFO + Seattle:               ~1100 km
    - Tokyo + Osaka:               ~395 km
  At < 1500 km we can plausibly say "the publisher is in this country or
  multi-country region." Above 1500 km the cluster covers a continent and
  drops to LOW.

Why 5 PEERS for HIGH (statistical floor):
  - 1-2 peers can be flukes — one well-connected peer happens to relay
    everything globally first, biasing what we see.
  - 3 is the minimum for triangulation interpretation (2 peers give a line,
    3 give an area).
  - 5 gives us margin against any one or two peers being misleading. Smaller
    than typical mempool first-second-tier propagation widths on Sepolia
    (anecdotally 10-30 peers ack a tx in <500ms), so reachable.

Why 3 PEERS for MEDIUM:
  Minimum count for which a "centroid" has triangulation meaning. Below 3
  the centroid is a midpoint or a single point.

Why ≥ 1 for LOW:
  Any geo-resolvable peer is data. Calling it LOW (not MEDIUM) keeps the
  promise that LOW means "treat with skepticism."

Why UNKNOWN on self-loop:
  When the publisher and the listener are the same node, the listener
  observes itself broadcasting. There is no "first hop" in the gossip
  sense — the tx originated where the listener is. Returning a centroid in
  this case would falsely suggest "the publisher's geography matches the
  listener's location." See Experiment B in prototype-scope-v1.md §7.

================================================================================
THESE THRESHOLDS ARE STARTING POINTS
================================================================================

They are calibrated for plausibility, not from data. Real Sepolia
observations in S15-S18 will tell us whether to keep, tighten, or loosen.
The variables HIGH_MIN_PEERS / HIGH_MAX_SPREAD_KM / etc. below are the
single tuning surface — change the numbers, re-run the experiments-log
analysis, decide.

What a re-tuning pass looks like is in the build-plan wrap-up notes (the
§5 tooling: tools/measure_centroid_accuracy.py and tools/peer_dominance.py
operate on the runs.jsonl produced by the listener under these thresholds).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable, Literal, Optional

from .geoip import GeoPoint

# --------------------------------------------------------------------------
# Constants — the single tuning surface for confidence calibration
# --------------------------------------------------------------------------

EARTH_RADIUS_KM = 6371.0
DEFAULT_WINDOW_MS = 500

HIGH_MIN_PEERS = 5
HIGH_MAX_SPREAD_KM = 500.0
MEDIUM_MIN_PEERS = 3
MEDIUM_MAX_SPREAD_KM = 1500.0

ConfidenceLabel = Literal["high", "medium", "low", "unknown"]


# --------------------------------------------------------------------------
# Data classes
# --------------------------------------------------------------------------


@dataclass
class PeerAnnouncement:
    """One observation: this peer (by enode) announced this tx_hash to our
    node at this monotonic timestamp. Geo is resolved at observation time
    by the caller (typically via geoip.lookup) and may be None for
    private / loopback / unresolvable IPs.

    delta_ms is None when the announcement is first stored. It is filled in
    by first_hop_set(...) on the returned (enriched) copies — the value is
    milliseconds since the FIRST announcement of this tx in the result set.
    """

    tx_hash: str
    peer_enode: str
    peer_ip: str
    received_at_ns: int
    delta_ms: Optional[float] = None
    geo: Optional[GeoPoint] = None


@dataclass(frozen=True)
class Cluster:
    """Computed cluster summary for a tx's first-hop set.

    centroid is the arithmetic mean of (lat, lon). The country/city fields
    are placeholders — there is no reverse-geo step in Phase 1. Verifier UI
    can show the centroid as raw coordinates plus a country guess via a
    secondary lookup if useful.
    """

    centroid: GeoPoint
    spread_km: float
    first_hop_count: int


# --------------------------------------------------------------------------
# Geometry
# --------------------------------------------------------------------------


def haversine_km(p1: GeoPoint, p2: GeoPoint) -> float:
    """Great-circle distance in kilometers, spherical-Earth approximation
    (~0.5% off the WGS-84 oblate-spheroid distance — fine for our purposes).
    """
    lat1 = math.radians(p1.lat)
    lat2 = math.radians(p2.lat)
    dlat = math.radians(p2.lat - p1.lat)
    dlon = math.radians(p2.lon - p1.lon)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    )
    c = 2 * math.asin(math.sqrt(a))
    return EARTH_RADIUS_KM * c


# --------------------------------------------------------------------------
# Pure functions over PeerAnnouncement lists
# --------------------------------------------------------------------------


def first_hop_set(
    announcements: Iterable[PeerAnnouncement],
    window_ms: int = DEFAULT_WINDOW_MS,
) -> list[PeerAnnouncement]:
    """Return announcements within window_ms of the FIRST observed
    announcement, deduplicated by peer_enode (keeping the earliest per
    peer). Result is sorted by received_at_ns ascending and each returned
    item has delta_ms set to (received_at_ns - first.received_at_ns) / 1e6.

    Returns [] for empty input. Never raises.

    Honest about its limits: this is OUR node's view of the first hop, not
    a publisher-side view. See prototype-scope-v1.md §0.3.
    """
    anns = list(announcements)
    if not anns:
        return []

    # Dedup by enode, keeping earliest per peer.
    by_enode: dict[str, PeerAnnouncement] = {}
    for a in anns:
        cur = by_enode.get(a.peer_enode)
        if cur is None or a.received_at_ns < cur.received_at_ns:
            by_enode[a.peer_enode] = a

    deduped = sorted(by_enode.values(), key=lambda a: a.received_at_ns)
    t0 = deduped[0].received_at_ns
    window_ns = window_ms * 1_000_000

    result: list[PeerAnnouncement] = []
    for a in deduped:
        delta_ns = a.received_at_ns - t0
        if delta_ns > window_ns:
            break
        result.append(
            PeerAnnouncement(
                tx_hash=a.tx_hash,
                peer_enode=a.peer_enode,
                peer_ip=a.peer_ip,
                received_at_ns=a.received_at_ns,
                delta_ms=delta_ns / 1_000_000.0,
                geo=a.geo,
            )
        )
    return result


def cluster_centroid(peers: Iterable[PeerAnnouncement]) -> Optional[Cluster]:
    """Returns Cluster(centroid, spread_km, first_hop_count) for the peers
    that have a geo set, or None if zero peers have geo.

    Centroid: arithmetic mean of lat/lon. Honest about being naive — for
    spreads above ~2000 km arithmetic mean diverges noticeably from the
    great-circle midpoint. By that point the cluster is in LOW-confidence
    territory and the centroid is misleading anyway, so the naive math is
    the right default. Spherical-centroid math is a Phase 1.5 experiment
    if data justifies it.

    Spread: max pairwise haversine distance across the peer set. With one
    peer the spread is 0.
    """
    geo_peers = [p for p in peers if p.geo is not None]
    if not geo_peers:
        return None

    n = len(geo_peers)
    centroid_lat = sum(p.geo.lat for p in geo_peers) / n  # type: ignore[union-attr]
    centroid_lon = sum(p.geo.lon for p in geo_peers) / n  # type: ignore[union-attr]

    if n == 1:
        spread_km = 0.0
    else:
        spread_km = 0.0
        for i in range(n):
            gi = geo_peers[i].geo
            assert gi is not None  # for type-checker; we filtered above
            for j in range(i + 1, n):
                gj = geo_peers[j].geo
                assert gj is not None
                d = haversine_km(gi, gj)
                if d > spread_km:
                    spread_km = d

    return Cluster(
        centroid=GeoPoint(
            lat=centroid_lat,
            lon=centroid_lon,
            country="(centroid)",
            city=None,
        ),
        spread_km=spread_km,
        first_hop_count=n,
    )


def confidence_label(
    first_hop_count: int,
    spread_km: Optional[float],
    self_loop: bool = False,
) -> ConfidenceLabel:
    """Apply the confidence rules documented in this module's docstring.

    Self-loop overrides everything (returns "unknown") because publisher ==
    listener makes the geography uninformative.
    """
    if self_loop:
        return "unknown"
    if first_hop_count == 0 or spread_km is None:
        return "unknown"
    if first_hop_count >= HIGH_MIN_PEERS and spread_km < HIGH_MAX_SPREAD_KM:
        return "high"
    if first_hop_count >= MEDIUM_MIN_PEERS and spread_km < MEDIUM_MAX_SPREAD_KM:
        return "medium"
    return "low"


def detect_self_loop(
    announcements: Iterable[PeerAnnouncement],
    listener_enode: Optional[str],
) -> bool:
    """True iff the FIRST announcement (by received_at_ns) is from the
    listener's own enode, OR the peer_ip is loopback / unspecified.

    listener_enode may be None when the listener doesn't know its own
    identity (hardhat case). In that mode only the loopback IP heuristic
    applies. False on empty input.
    """
    anns = list(announcements)
    if not anns:
        return False
    first = min(anns, key=lambda a: a.received_at_ns)
    if listener_enode is not None and first.peer_enode == listener_enode:
        return True
    # Loopback / unspecified IP heuristic — catches "publisher is on the
    # same machine as the listener" even without enode awareness.
    if first.peer_ip in ("127.0.0.1", "::1", "0.0.0.0", "", "localhost"):
        return True
    return False


# --------------------------------------------------------------------------
# AnnouncementLedger — in-memory storage for mock + tests
# --------------------------------------------------------------------------


class AnnouncementLedger:
    """In-memory dict[tx_hash, dict[peer_enode, PeerAnnouncement]].

    Used by mock/listen.py and unit tests. Production substitutes a
    db-backed equivalent (db.py) with the same add() / for_tx() interface.

    Idempotent on (tx_hash, peer_enode): re-adding the same peer for the
    same tx keeps the EARLIER announcement (smaller received_at_ns). This
    matches first_hop_set's dedup semantics so the ledger and the pure
    function agree.
    """

    def __init__(self) -> None:
        self._by_tx: dict[str, dict[str, PeerAnnouncement]] = {}

    def add(self, ann: PeerAnnouncement) -> None:
        per_tx = self._by_tx.setdefault(ann.tx_hash, {})
        existing = per_tx.get(ann.peer_enode)
        if existing is None or ann.received_at_ns < existing.received_at_ns:
            per_tx[ann.peer_enode] = ann

    def for_tx(self, tx_hash: str) -> list[PeerAnnouncement]:
        return list(self._by_tx.get(tx_hash, {}).values())

    def all_tx_hashes(self) -> list[str]:
        return list(self._by_tx.keys())

    def clear(self) -> None:
        self._by_tx.clear()
