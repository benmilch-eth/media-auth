"""Unit tests for tools.peer_dominance — top-5 share fail signal."""
from __future__ import annotations

import pytest

from listener.db import SqliteLedger
from listener.peers import PeerAnnouncement
from tools.peer_dominance import FAIL_TOP5_SHARE, compute_dominance
from tools.tests.fixtures import (
    synthesize_dominant_ledger_announcements,
    synthesize_healthy_ledger_announcements,
)


def _populate_ledger(ledger: SqliteLedger, tuples) -> None:
    for tx, enode, ip, t_ms in tuples:
        ledger.add(
            PeerAnnouncement(
                tx_hash=tx,
                peer_enode=enode,
                peer_ip=ip,
                received_at_ns=int(t_ms * 1_000_000),
                delta_ms=None,
                geo=None,
            )
        )


def test_dominance_fails_when_three_peers_dominate():
    """3 peers appear in every tx, plus 1 random per tx. Top-3 share = 75%."""
    ledger = SqliteLedger(":memory:")
    _populate_ledger(ledger, synthesize_dominant_ledger_announcements())
    report = compute_dominance(ledger)
    assert report.total_txs == 10
    assert report.total_first_hop_hits == 40
    assert report.top5_share > FAIL_TOP5_SHARE
    assert report.verdict == "FAIL"
    # Top 3 should be the dominators
    top_enodes = [p.enode for p in report.top_peers[:3]]
    assert all("DOMINATOR" in e for e in top_enodes)


def test_dominance_passes_with_healthy_distribution():
    ledger = SqliteLedger(":memory:")
    _populate_ledger(ledger, synthesize_healthy_ledger_announcements())
    report = compute_dominance(ledger)
    assert report.total_txs == 20
    assert report.top5_share <= FAIL_TOP5_SHARE
    assert report.verdict == "PASS"


def test_dominance_empty_ledger_fails():
    ledger = SqliteLedger(":memory:")
    report = compute_dominance(ledger)
    assert report.total_txs == 0
    assert report.total_first_hop_hits == 0
    assert report.verdict == "FAIL"
    assert "no first-hop announcements" in report.verdict_reason


def test_dominance_top_peer_shares_sum_correctly():
    ledger = SqliteLedger(":memory:")
    _populate_ledger(ledger, synthesize_dominant_ledger_announcements())
    report = compute_dominance(ledger, top_n=4)
    # Total share of top-4 should be ≤ 1.0; top-3 should be 30/40 = 0.75
    total = sum(p.share for p in report.top_peers)
    assert total <= 1.0
    assert report.top_peers[0].hits == 10  # each dominator hits 10 txs
    assert report.top_peers[0].share == pytest.approx(0.25)


def test_dominance_window_excludes_late_peers():
    """A peer arriving outside the window_ms should NOT be counted in
    first-hop hits even if it hits every tx."""
    ledger = SqliteLedger(":memory:")
    # 5 txs, each with one in-window peer + one late peer
    for i in range(5):
        tx = "0x" + f"{i:064x}"
        ledger.add(
            PeerAnnouncement(
                tx_hash=tx,
                peer_enode="early-peer",
                peer_ip="1.1.1.1",
                received_at_ns=0,
                delta_ms=None,
                geo=None,
            )
        )
        ledger.add(
            PeerAnnouncement(
                tx_hash=tx,
                peer_enode="LATE-peer",
                peer_ip="2.2.2.2",
                received_at_ns=int(2000 * 1_000_000),  # 2 seconds — outside 500ms
                delta_ms=None,
                geo=None,
            )
        )
    report = compute_dominance(ledger, window_ms=500)
    enodes = {p.enode for p in report.top_peers}
    assert "early-peer" in enodes
    assert "LATE-peer" not in enodes
