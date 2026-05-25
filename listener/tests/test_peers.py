"""Unit tests for listener.peers — the geography core.

These tests exercise the cluster math against synthetic inputs that resemble
production traffic. The five reference cities below are the realistic peer
locations we expect to encounter once Sepolia data starts flowing:

  - Helsinki, FI         (likely European Sepolia validators / nodes)
  - Frankfurt, DE        (densest single Sepolia node region — many in DE)
  - Clifton, NJ, USA     (Ben's home-listener vantage point)
  - Singapore            (Asia-Pacific Sepolia presence)
  - SFO, USA             (US west-coast vantage)

Reference distances (great-circle, used for asserting the math is correct):
  Helsinki  ↔ Frankfurt    ≈ 1516 km
  Helsinki  ↔ Clifton      ≈ 6720 km
  Helsinki  ↔ Singapore    ≈ 9450 km
  Helsinki  ↔ SFO          ≈ 8650 km
  Frankfurt ↔ Clifton      ≈ 6230 km
  Frankfurt ↔ Singapore    ≈ 10260 km
  Frankfurt ↔ SFO          ≈ 9120 km
  Clifton   ↔ Singapore    ≈ 15470 km
  Clifton   ↔ SFO          ≈ 4123 km
  Singapore ↔ SFO          ≈ 13580 km

Run from the listener/ directory:
    pytest tests/test_peers.py -v
"""
from __future__ import annotations

import pytest

from listener.geoip import GeoPoint
from listener.peers import (
    AnnouncementLedger,
    Cluster,
    HIGH_MAX_SPREAD_KM,
    HIGH_MIN_PEERS,
    MEDIUM_MAX_SPREAD_KM,
    MEDIUM_MIN_PEERS,
    PeerAnnouncement,
    cluster_centroid,
    confidence_label,
    detect_self_loop,
    first_hop_set,
    haversine_km,
)

# --------------------------------------------------------------------------
# Reference geographies — realistic peer locations for Sepolia
# --------------------------------------------------------------------------

HELSINKI = GeoPoint(60.17, 24.94, "FI", "Helsinki")
FRANKFURT = GeoPoint(50.11, 8.68, "DE", "Frankfurt")
BERLIN = GeoPoint(52.52, 13.40, "DE", "Berlin")
CLIFTON = GeoPoint(40.86, -74.16, "US", "Clifton")
MANHATTAN = GeoPoint(40.71, -74.01, "US", "New York")
NEWARK = GeoPoint(40.74, -74.17, "US", "Newark")
PHILADELPHIA = GeoPoint(39.95, -75.17, "US", "Philadelphia")
BOSTON = GeoPoint(42.36, -71.06, "US", "Boston")
SINGAPORE = GeoPoint(1.35, 103.82, "SG", "Singapore")
SFO = GeoPoint(37.77, -122.42, "US", "San Francisco")

# Convenience: 1 ms in nanoseconds
MS = 1_000_000


def _ann(
    tx: str,
    enode: str,
    ip: str,
    t_ms: float,
    geo: GeoPoint | None,
) -> PeerAnnouncement:
    """Test helper. t_ms is the (synthetic) arrival time in milliseconds since
    some reference t0. Stored on the announcement as received_at_ns =
    int(t_ms * 1e6)."""
    return PeerAnnouncement(
        tx_hash=tx,
        peer_enode=enode,
        peer_ip=ip,
        received_at_ns=int(t_ms * MS),
        delta_ms=None,
        geo=geo,
    )


# --------------------------------------------------------------------------
# Haversine math
# --------------------------------------------------------------------------


def test_haversine_identity():
    assert haversine_km(CLIFTON, CLIFTON) == pytest.approx(0.0, abs=1e-6)
    assert haversine_km(SINGAPORE, SINGAPORE) == pytest.approx(0.0, abs=1e-6)


def test_haversine_symmetry():
    assert haversine_km(HELSINKI, FRANKFURT) == pytest.approx(
        haversine_km(FRANKFURT, HELSINKI), rel=1e-9
    )


def test_haversine_known_distance_helsinki_frankfurt():
    # Reference: ~1516 km
    d = haversine_km(HELSINKI, FRANKFURT)
    assert 1450 < d < 1600


def test_haversine_known_distance_frankfurt_clifton():
    # Reference: ~6230 km
    d = haversine_km(FRANKFURT, CLIFTON)
    assert 6100 < d < 6400


def test_haversine_known_distance_clifton_sfo():
    # Reference: ~4123 km
    d = haversine_km(CLIFTON, SFO)
    assert 4000 < d < 4250


def test_haversine_known_distance_singapore_sfo():
    # Reference: ~13580 km
    d = haversine_km(SINGAPORE, SFO)
    assert 13400 < d < 13750


def test_haversine_triangle_inequality():
    # Real-world spot-check that the formula respects geometry
    a = haversine_km(HELSINKI, FRANKFURT)
    b = haversine_km(FRANKFURT, BERLIN)
    c = haversine_km(HELSINKI, BERLIN)
    assert c <= a + b + 1.0  # +1 km tolerance for floating point


# --------------------------------------------------------------------------
# first_hop_set — windowing and dedup
# --------------------------------------------------------------------------


def test_first_hop_set_empty_input():
    assert first_hop_set([]) == []


def test_first_hop_set_window_includes_within_500ms():
    # Three peers within the window, one outside
    anns = [
        _ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT),
        _ann("0xtx1", "enodeB", "1.1.1.2", 120, BERLIN),
        _ann("0xtx1", "enodeC", "1.1.1.3", 480, HELSINKI),
        _ann("0xtx1", "enodeD", "1.1.1.4", 800, SINGAPORE),  # outside
    ]
    result = first_hop_set(anns, window_ms=500)
    assert len(result) == 3
    enodes = {a.peer_enode for a in result}
    assert enodes == {"enodeA", "enodeB", "enodeC"}


def test_first_hop_set_delta_ms_set_correctly():
    anns = [
        _ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT),
        _ann("0xtx1", "enodeB", "1.1.1.2", 120, BERLIN),
        _ann("0xtx1", "enodeC", "1.1.1.3", 480, HELSINKI),
    ]
    result = first_hop_set(anns, window_ms=500)
    by_enode = {a.peer_enode: a for a in result}
    assert by_enode["enodeA"].delta_ms == pytest.approx(0.0)
    assert by_enode["enodeB"].delta_ms == pytest.approx(120.0)
    assert by_enode["enodeC"].delta_ms == pytest.approx(480.0)


def test_first_hop_set_dedup_keeps_earliest():
    # Same enode announces twice; first_hop_set should treat as one peer
    anns = [
        _ann("0xtx1", "enodeA", "1.1.1.1", 100, FRANKFURT),
        _ann("0xtx1", "enodeA", "1.1.1.1", 50, FRANKFURT),  # earlier
        _ann("0xtx1", "enodeB", "1.1.1.2", 200, BERLIN),
    ]
    result = first_hop_set(anns, window_ms=500)
    assert len(result) == 2
    a_entry = next(a for a in result if a.peer_enode == "enodeA")
    assert a_entry.received_at_ns == 50 * MS
    # delta_ms should be 0 (a_entry IS the first observed)
    assert a_entry.delta_ms == pytest.approx(0.0)


def test_first_hop_set_results_sorted_by_arrival():
    anns = [
        _ann("0xtx1", "enodeC", "1.1.1.3", 480, HELSINKI),
        _ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT),
        _ann("0xtx1", "enodeB", "1.1.1.2", 120, BERLIN),
    ]
    result = first_hop_set(anns)
    assert [a.peer_enode for a in result] == ["enodeA", "enodeB", "enodeC"]


# --------------------------------------------------------------------------
# cluster_centroid — math + edge cases
# --------------------------------------------------------------------------


def test_cluster_centroid_no_geo_returns_none():
    anns = [
        _ann("0xtx1", "enodeA", "1.1.1.1", 0, None),
        _ann("0xtx1", "enodeB", "1.1.1.2", 100, None),
    ]
    assert cluster_centroid(anns) is None


def test_cluster_centroid_single_peer_zero_spread():
    anns = [_ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT)]
    cluster = cluster_centroid(anns)
    assert cluster is not None
    assert cluster.first_hop_count == 1
    assert cluster.spread_km == 0.0
    assert cluster.centroid.lat == pytest.approx(FRANKFURT.lat)
    assert cluster.centroid.lon == pytest.approx(FRANKFURT.lon)


def test_cluster_centroid_two_peer_centroid_is_midpoint():
    anns = [
        _ann("0xtx1", "enodeA", "1.1.1.1", 0, HELSINKI),
        _ann("0xtx1", "enodeB", "1.1.1.2", 100, FRANKFURT),
    ]
    cluster = cluster_centroid(anns)
    assert cluster is not None
    assert cluster.centroid.lat == pytest.approx((HELSINKI.lat + FRANKFURT.lat) / 2)
    assert cluster.centroid.lon == pytest.approx((HELSINKI.lon + FRANKFURT.lon) / 2)
    # Spread is the haversine between the two peers
    assert cluster.spread_km == pytest.approx(haversine_km(HELSINKI, FRANKFURT))


def test_cluster_centroid_ignores_peers_without_geo():
    # 3 with geo + 2 without; centroid should average only the 3 with geo
    anns = [
        _ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT),
        _ann("0xtx1", "enodeB", "1.1.1.2", 50, BERLIN),
        _ann("0xtx1", "enodeC", "1.1.1.3", 100, HELSINKI),
        _ann("0xtx1", "enodeD", "1.1.1.4", 150, None),
        _ann("0xtx1", "enodeE", "1.1.1.5", 200, None),
    ]
    cluster = cluster_centroid(anns)
    assert cluster is not None
    assert cluster.first_hop_count == 3


# --------------------------------------------------------------------------
# Real-distance scenarios mapped to confidence labels
# --------------------------------------------------------------------------


def test_scenario_nyc_metro_is_high_confidence():
    """5 peers in NJ/NYC/PHL/BOS metro region — spread under 500 km, count
    at the HIGH minimum. This is the prototype's "best case" first hop."""
    tx = "0xnyc"
    anns = [
        _ann(tx, "n1", "10.0.0.1", 0, CLIFTON),
        _ann(tx, "n2", "10.0.0.2", 80, MANHATTAN),
        _ann(tx, "n3", "10.0.0.3", 150, NEWARK),
        _ann(tx, "n4", "10.0.0.4", 290, PHILADELPHIA),
        _ann(tx, "n5", "10.0.0.5", 470, BOSTON),
    ]
    fh = first_hop_set(anns)
    cluster = cluster_centroid(fh)
    assert cluster is not None
    assert cluster.first_hop_count == 5
    # Boston ↔ Philadelphia is the max pairwise (~436 km), under 500
    assert cluster.spread_km < HIGH_MAX_SPREAD_KM
    assert (
        confidence_label(cluster.first_hop_count, cluster.spread_km, self_loop=False)
        == "high"
    )


def test_scenario_helsinki_frankfurt_just_over_medium_threshold_is_low():
    """3 European peers spanning Helsinki to Frankfurt — max pairwise is
    ~1515 km, just OVER the MEDIUM spread cap of 1500 km. This is a
    deliberate boundary test: cluster looks European-regional but the
    threshold rule resolves it as LOW.

    What this documents: the rule is strict (< 1500 km), and a publisher
    distributed across the continent's full N-S extent does not get
    "medium" credit. A genuinely-medium European cluster fits inside one
    region (see test_scenario_central_european_cluster_is_medium_confidence
    below)."""
    tx = "0xeu_boundary"
    anns = [
        _ann(tx, "n1", "10.0.0.1", 0, FRANKFURT),
        _ann(tx, "n2", "10.0.0.2", 120, BERLIN),
        _ann(tx, "n3", "10.0.0.3", 350, HELSINKI),
    ]
    fh = first_hop_set(anns)
    cluster = cluster_centroid(fh)
    assert cluster is not None
    assert cluster.first_hop_count == 3
    # Helsinki ↔ Frankfurt ≈ 1515 km, just over MEDIUM_MAX_SPREAD_KM = 1500.
    assert cluster.spread_km > MEDIUM_MAX_SPREAD_KM
    assert cluster.spread_km < MEDIUM_MAX_SPREAD_KM + 100  # not WAY over
    label = confidence_label(
        cluster.first_hop_count, cluster.spread_km, self_loop=False
    )
    assert label == "low"


def test_scenario_central_european_cluster_is_medium_confidence():
    """3 peers in Central Europe — spread well under 1500 km. Squarely
    medium-confidence territory."""
    tx = "0xceu"
    anns = [
        _ann(tx, "n1", "10.0.0.1", 0, FRANKFURT),
        _ann(tx, "n2", "10.0.0.2", 100, BERLIN),
        # Vienna would be in real life; reusing Frankfurt-style coords for
        # "another DE/AT-ish point". Frankfurt + Berlin alone is only 2 peers
        # so we also include a third near them.
        _ann(tx, "n3", "10.0.0.3", 300, GeoPoint(48.21, 16.37, "AT", "Vienna")),
    ]
    fh = first_hop_set(anns)
    cluster = cluster_centroid(fh)
    assert cluster is not None
    assert cluster.first_hop_count == 3
    assert cluster.spread_km < MEDIUM_MAX_SPREAD_KM
    assert cluster.spread_km > HIGH_MAX_SPREAD_KM  # confirm it's NOT "high"
    assert (
        confidence_label(cluster.first_hop_count, cluster.spread_km, self_loop=False)
        == "medium"
    )


def test_scenario_global_noise_is_low_confidence():
    """3 peers spread across continents (Helsinki + Singapore + SFO) — the
    "we have data but it's basically global" case."""
    tx = "0xglobal"
    anns = [
        _ann(tx, "n1", "10.0.0.1", 0, HELSINKI),
        _ann(tx, "n2", "10.0.0.2", 200, SINGAPORE),
        _ann(tx, "n3", "10.0.0.3", 400, SFO),
    ]
    fh = first_hop_set(anns)
    cluster = cluster_centroid(fh)
    assert cluster is not None
    assert cluster.spread_km > MEDIUM_MAX_SPREAD_KM
    assert (
        confidence_label(cluster.first_hop_count, cluster.spread_km, self_loop=False)
        == "low"
    )


def test_scenario_single_european_peer_is_low_confidence():
    """1 peer with geo — spread is 0 (single point) but count is below
    medium threshold. LOW."""
    tx = "0xsingle"
    anns = [_ann(tx, "n1", "10.0.0.1", 0, FRANKFURT)]
    fh = first_hop_set(anns)
    cluster = cluster_centroid(fh)
    assert cluster is not None
    assert cluster.first_hop_count == 1
    assert cluster.spread_km == 0.0
    assert (
        confidence_label(cluster.first_hop_count, cluster.spread_km, self_loop=False)
        == "low"
    )


def test_scenario_no_peers_with_geo_is_unknown():
    tx = "0xnogeo"
    anns = [
        _ann(tx, "n1", "10.0.0.1", 0, None),
        _ann(tx, "n2", "10.0.0.2", 100, None),
    ]
    fh = first_hop_set(anns)
    cluster = cluster_centroid(fh)
    # Cluster should be None; if we naively pass count/spread to
    # confidence_label, count=0 → unknown
    assert cluster is None
    assert confidence_label(0, None, self_loop=False) == "unknown"


# --------------------------------------------------------------------------
# Self-loop detection
# --------------------------------------------------------------------------


def test_self_loop_detected_by_listener_enode():
    listener_enode = "enode://abc@1.2.3.4:30303"
    anns = [
        _ann("0xtx1", listener_enode, "1.2.3.4", 0, CLIFTON),
        _ann("0xtx1", "enodeOther", "5.6.7.8", 100, FRANKFURT),
    ]
    assert detect_self_loop(anns, listener_enode) is True


def test_self_loop_detected_by_loopback_ip():
    anns = [_ann("0xtx1", "enodeWhatever", "127.0.0.1", 0, None)]
    # Even without a known listener_enode, loopback IP is a self-loop signal
    assert detect_self_loop(anns, listener_enode=None) is True


def test_self_loop_not_detected_when_first_is_remote_peer():
    listener_enode = "enode://abc@1.2.3.4:30303"
    anns = [
        _ann("0xtx1", "enodeRemote", "5.6.7.8", 0, FRANKFURT),
        _ann("0xtx1", listener_enode, "1.2.3.4", 100, CLIFTON),
    ]
    # Listener's own enode appears, but NOT first → not a self-loop
    assert detect_self_loop(anns, listener_enode) is False


def test_self_loop_overrides_high_confidence_to_unknown():
    """Even with a textbook NYC-metro 5-peer cluster, if the listener IS
    the publisher, the label must be UNKNOWN. Forces honesty per
    Experiment B in prototype-scope-v1.md §7."""
    label = confidence_label(first_hop_count=5, spread_km=400.0, self_loop=True)
    assert label == "unknown"


def test_self_loop_empty_announcements_returns_false():
    assert detect_self_loop([], listener_enode="anything") is False


# --------------------------------------------------------------------------
# AnnouncementLedger
# --------------------------------------------------------------------------


def test_ledger_idempotent_keeps_earliest():
    ledger = AnnouncementLedger()
    ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 100, FRANKFURT))
    ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 50, FRANKFURT))  # earlier
    ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 200, FRANKFURT))  # later
    stored = ledger.for_tx("0xtx1")
    assert len(stored) == 1
    assert stored[0].received_at_ns == 50 * MS


def test_ledger_separates_distinct_txs():
    ledger = AnnouncementLedger()
    ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT))
    ledger.add(_ann("0xtx2", "enodeA", "1.1.1.1", 0, FRANKFURT))
    assert len(ledger.for_tx("0xtx1")) == 1
    assert len(ledger.for_tx("0xtx2")) == 1
    assert set(ledger.all_tx_hashes()) == {"0xtx1", "0xtx2"}


def test_ledger_for_unknown_tx_returns_empty_list():
    ledger = AnnouncementLedger()
    assert ledger.for_tx("0xnope") == []


def test_ledger_clear():
    ledger = AnnouncementLedger()
    ledger.add(_ann("0xtx1", "enodeA", "1.1.1.1", 0, FRANKFURT))
    ledger.clear()
    assert ledger.all_tx_hashes() == []


# --------------------------------------------------------------------------
# Confidence-label edge cases — boundary semantics
# --------------------------------------------------------------------------


def test_confidence_label_at_exact_high_spread_boundary_is_medium():
    # spread < HIGH_MAX_SPREAD_KM is strict — exactly 500 falls to medium
    label = confidence_label(
        first_hop_count=HIGH_MIN_PEERS,
        spread_km=HIGH_MAX_SPREAD_KM,
        self_loop=False,
    )
    assert label == "medium"


def test_confidence_label_at_exact_medium_spread_boundary_is_low():
    label = confidence_label(
        first_hop_count=MEDIUM_MIN_PEERS,
        spread_km=MEDIUM_MAX_SPREAD_KM,
        self_loop=False,
    )
    assert label == "low"


def test_confidence_label_below_medium_min_peers_is_low_even_if_tight():
    # 2 peers, very tight spread — count gates this to LOW
    label = confidence_label(first_hop_count=2, spread_km=10.0, self_loop=False)
    assert label == "low"


def test_confidence_label_zero_count_is_unknown():
    assert confidence_label(0, 0.0, self_loop=False) == "unknown"
    assert confidence_label(0, None, self_loop=False) == "unknown"
