"""fixtures.py — adversarial RunRecord + ledger fixtures for tools/ tests.

These are NOT happy-path examples. They exercise the cases that would
change project-direction decisions: a clean PASS, a Helsinki-Frankfurt
boundary that should label LOW, a VPN-via-Frankfurt with the centroid
shifting away from the truth label, and a peer-dominance fail mode.
"""
from __future__ import annotations

from typing import Optional

from tools.runs_schema import RunRecord


# Reference geographies (matching tests/test_peers.py)
CLIFTON_LAT, CLIFTON_LON = 40.86, -74.16
FRANKFURT_LAT, FRANKFURT_LON = 50.11, 8.68
HELSINKI_LAT, HELSINKI_LON = 60.17, 24.94
SINGAPORE_LAT, SINGAPORE_LON = 1.35, 103.82
SFO_LAT, SFO_LON = 37.77, -122.42
BERLIN_LAT, BERLIN_LON = 52.52, 13.40


def _run(
    run_id: str,
    listener_id: str,
    publisher_via: str,
    truth_lat: float,
    truth_lon: float,
    truth_label: str,
    centroid_lat: Optional[float],
    centroid_lon: Optional[float],
    spread_km: Optional[float] = None,
    confidence: str = "high",
    first_hop_count: int = 5,
    self_loop: bool = False,
    pair: Optional[str] = None,
    tx_hash: Optional[str] = None,
) -> RunRecord:
    return RunRecord(
        run_id=run_id,
        run_id_pair=pair,
        publisher_truth_lat=truth_lat,
        publisher_truth_lon=truth_lon,
        publisher_truth_label=truth_label,
        publisher_via=publisher_via,
        tx_hash=tx_hash or ("0x" + run_id.replace("-", "").ljust(64, "a")[:64]),
        broadcast_at_unix=1700000000,
        listener_id=listener_id,
        first_hop_count=first_hop_count,
        centroid_lat=centroid_lat,
        centroid_lon=centroid_lon,
        spread_km=spread_km,
        confidence=confidence,
        self_loop_detected=self_loop,
    )


# --------------------------------------------------------------------------
# Adversarial scenario A: clean PASS for direct NJ broadcasts
# --------------------------------------------------------------------------
# Five direct NJ broadcasts, ben-laptop listener. Centroids all within
# ~50 km of Clifton. Expected verdict: PASS.

def scenario_clean_nj_pass() -> list[RunRecord]:
    truth = (CLIFTON_LAT, CLIFTON_LON, "Clifton NJ")
    return [
        _run(
            run_id=f"nj-direct-{i:02d}",
            listener_id="ben-laptop",
            publisher_via="direct",
            truth_lat=truth[0],
            truth_lon=truth[1],
            truth_label=truth[2],
            # Centroids drift ~30-100 km around Clifton
            centroid_lat=truth[0] + dlat,
            centroid_lon=truth[1] + dlon,
            spread_km=350.0,
            confidence="high",
            first_hop_count=6,
        )
        for i, (dlat, dlon) in enumerate(
            [(0.1, 0.05), (-0.2, 0.15), (0.05, -0.3), (-0.1, 0.4), (0.3, -0.2)],
            1,
        )
    ]


# --------------------------------------------------------------------------
# Adversarial scenario B: Helsinki↔Frankfurt 1515 km cluster → label LOW
# --------------------------------------------------------------------------
# Documented finding from peers.py boundary tests. The centroid for a
# Helsinki+Frankfurt+Berlin cluster sits roughly halfway between Frankfurt
# and Helsinki — about 700 km from a Frankfurt ground truth, well outside
# the PASS cap but still within SOFT_PASS for a single run. Across 3 such
# runs, the median is ~700 km → SOFT_PASS for that group.

def scenario_helsinki_frankfurt_soft_pass() -> list[RunRecord]:
    """Publisher truth = Frankfurt; centroid lands halfway to Helsinki
    because a peer in Helsinki was in the first-hop set. Distance from
    Frankfurt to centroid ≈ 700 km."""
    centroid_lat = (FRANKFURT_LAT + HELSINKI_LAT + BERLIN_LAT) / 3  # ≈ 54.27
    centroid_lon = (FRANKFURT_LON + HELSINKI_LON + BERLIN_LON) / 3  # ≈ 15.67
    return [
        _run(
            run_id=f"frankfurt-direct-{i:02d}",
            listener_id="hetzner-fra1",
            publisher_via="direct",
            truth_lat=FRANKFURT_LAT,
            truth_lon=FRANKFURT_LON,
            truth_label="Frankfurt DE",
            centroid_lat=centroid_lat,
            centroid_lon=centroid_lon,
            spread_km=1515.0,
            confidence="low",  # per the boundary finding
            first_hop_count=3,
        )
        for i in range(1, 4)
    ]


# --------------------------------------------------------------------------
# Adversarial scenario C: VPN-via-Frankfurt — centroid follows VPN endpoint
# --------------------------------------------------------------------------
# Publisher truth = Clifton NJ. Direct broadcasts cluster in NJ.
# VPN-via-Frankfurt broadcasts cluster in Frankfurt. Pairs share
# run_id_pair. Distinguishability tool should report PASS.

def scenario_vpn_distinguishable_pass() -> list[RunRecord]:
    runs: list[RunRecord] = []
    for i in range(1, 6):
        pair = f"pair-vpn-{i:02d}"
        runs.append(
            _run(
                run_id=f"nj-direct-vpn-pair-{i:02d}",
                listener_id="ben-laptop",
                publisher_via="direct",
                truth_lat=CLIFTON_LAT,
                truth_lon=CLIFTON_LON,
                truth_label="Clifton NJ",
                centroid_lat=CLIFTON_LAT + 0.1,
                centroid_lon=CLIFTON_LON + 0.05,
                spread_km=300.0,
                confidence="high",
                first_hop_count=6,
                pair=pair,
            )
        )
        runs.append(
            _run(
                run_id=f"nj-via-fra-pair-{i:02d}",
                listener_id="ben-laptop",
                publisher_via="vpn-frankfurt",
                truth_lat=CLIFTON_LAT,
                truth_lon=CLIFTON_LON,
                truth_label="Clifton NJ",
                centroid_lat=FRANKFURT_LAT + 0.1,
                centroid_lon=FRANKFURT_LON + 0.05,
                spread_km=400.0,
                confidence="high",
                first_hop_count=5,
                pair=pair,
            )
        )
    return runs


# --------------------------------------------------------------------------
# Adversarial scenario D: VPN NOT distinguishable (FAIL)
# --------------------------------------------------------------------------
# Centroids barely move between direct and VPN — listener bias dominates,
# OR VPN tunnel doesn't actually re-route the gossip. Expected: FAIL.

def scenario_vpn_indistinguishable_fail() -> list[RunRecord]:
    runs: list[RunRecord] = []
    for i in range(1, 6):
        pair = f"badpair-{i:02d}"
        runs.append(
            _run(
                run_id=f"nj-direct-bad-{i:02d}",
                listener_id="ben-laptop",
                publisher_via="direct",
                truth_lat=CLIFTON_LAT,
                truth_lon=CLIFTON_LON,
                truth_label="Clifton NJ",
                centroid_lat=CLIFTON_LAT,
                centroid_lon=CLIFTON_LON,
                spread_km=300.0,
                confidence="high",
                first_hop_count=6,
                pair=pair,
            )
        )
        runs.append(
            _run(
                run_id=f"nj-via-fra-bad-{i:02d}",
                listener_id="ben-laptop",
                publisher_via="vpn-frankfurt",
                truth_lat=CLIFTON_LAT,
                truth_lon=CLIFTON_LON,
                truth_label="Clifton NJ",
                # Listener still sees ~NJ — VPN didn't re-route gossip.
                centroid_lat=CLIFTON_LAT + 0.5,
                centroid_lon=CLIFTON_LON + 0.5,
                spread_km=400.0,
                confidence="high",
                first_hop_count=5,
                pair=pair,
            )
        )
    return runs


# --------------------------------------------------------------------------
# Adversarial scenario E: peer-dominance ledger that should FAIL
# --------------------------------------------------------------------------
# 10 distinct txs, each with the same 3 dominant peers showing up first,
# plus 1-2 random peers. Top-5 peers cover > 60% of first-hop hits.
# Returns (announcements_to_insert, n_txs).

def synthesize_dominant_ledger_announcements():
    """Returns a list of (tx_hash, enode, ip, t_ms_offset) tuples to feed
    into a SqliteLedger. Top-3 enodes appear in EVERY tx; 2 random enodes
    appear once each across all txs. Expected: top-5 share ≈ 30/40 = 75%."""
    out = []
    dominant = ["enode-DOMINATOR-1", "enode-DOMINATOR-2", "enode-DOMINATOR-3"]
    # 10 txs. Each tx: 3 dominators always announce within window, plus
    # 1 random non-dominator each tx (so total non-dominator hits = 10).
    for i in range(10):
        tx = "0x" + f"{i:064x}"
        for j, d in enumerate(dominant):
            out.append((tx, d, f"1.2.3.{j + 1}", j * 50))  # 0/50/100ms
        out.append((tx, f"random-enode-{i}", f"5.6.7.{i + 10}", 200))
    # Total first-hop hits: 10 txs × 4 peers = 40
    # Top-3 dominators each have 10 hits → 30 hits → 75% share for top-3
    # alone, certainly > 60% for top-5.
    return out


def synthesize_healthy_ledger_announcements():
    """Healthy-distribution case: 20 txs, each with 4 mostly-distinct peers.
    Top-5 share well below 60%. Expected: PASS."""
    out = []
    for i in range(20):
        tx = "0x" + f"{i:064x}"
        # Each tx pulls from a pool of ~40 distinct enodes, with rotation
        for j in range(4):
            enode_idx = (i * 4 + j) % 40
            out.append((tx, f"enode-{enode_idx:02d}", f"10.{enode_idx}.0.1", j * 50))
    # 20 txs × 4 peers = 80 hits, distributed across 40 enodes → ~2 hits/peer
    # Top-5 share: ~5 × 2 / 80 = ~12% (well below 60%)
    return out
