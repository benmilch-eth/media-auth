"""peer_dominance.py — Phase 1 §5 fail-signal check.

If a small set of peers shows up in MOST first-hop sets (regardless of
publisher location), the geography signal is broken — what we'd be
"measuring" is actually "the topology of the most-connected nodes on
Sepolia," not the publisher's position.

Verdict (verbatim from prototype-scope-v1.md §5):

    FAIL: top-5 peers cover > 60% of first-hop hits across geographically
          diverse publishers — signal is noise, project pivots
    PASS: anything else

Reads peer_announcements directly from the listener's SQLite — does NOT
read runs.jsonl. (runs.jsonl is the per-tx summary; this tool needs the
raw per-peer ledger to count enode-frequency.)

Usage:
    python tools/peer_dominance.py path/to/media-auth.db
    python tools/peer_dominance.py path/to/media-auth.db --window-ms 500
    python tools/peer_dominance.py path/to/media-auth.db --top 10
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Optional

# Make listener importable when running from repo root.
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT / "listener") not in sys.path:
    sys.path.insert(0, str(_ROOT / "listener"))

from listener.db import SqliteLedger  # noqa: E402
from listener.peers import first_hop_set  # noqa: E402


FAIL_TOP5_SHARE = 0.60  # > 60% top-5 share is the §5 fail signal


Verdict = Literal["PASS", "FAIL"]


@dataclass
class PeerRow:
    enode: str
    hits: int
    share: float  # 0.0–1.0


@dataclass
class DominanceReport:
    total_txs: int                  # txs that contributed at least 1 first-hop peer
    total_first_hop_hits: int       # sum across all txs
    top_peers: list[PeerRow] = field(default_factory=list)
    top5_share: float = 0.0
    verdict: Verdict = "FAIL"
    verdict_reason: str = ""


def compute_dominance(
    ledger: SqliteLedger,
    window_ms: int = 500,
    top_n: int = 10,
) -> DominanceReport:
    """Aggregate first-hop peer-enode counts across all txs in the ledger.

    The first-hop set per tx is computed by peers.first_hop_set with
    window_ms — same windowing the live api uses. We do NOT count a peer
    multiple times for the same tx (first_hop_set deduplicates by enode).
    """
    counter: Counter[str] = Counter()
    total_txs = 0

    for tx_hash in ledger.all_tx_hashes():
        announcements = ledger.for_tx(tx_hash)
        fh = first_hop_set(announcements, window_ms=window_ms)
        if not fh:
            continue
        total_txs += 1
        for ann in fh:
            counter[ann.peer_enode] += 1

    total_hits = sum(counter.values())
    if total_hits == 0:
        return DominanceReport(
            total_txs=0,
            total_first_hop_hits=0,
            verdict="FAIL",
            verdict_reason="no first-hop announcements observed — listener has no data",
        )

    top_peers = [
        PeerRow(enode=enode, hits=hits, share=hits / total_hits)
        for enode, hits in counter.most_common(top_n)
    ]
    top5_share = sum(p.share for p in top_peers[:5])

    if top5_share > FAIL_TOP5_SHARE:
        verdict: Verdict = "FAIL"
        reason = (
            f"top-5 peers account for {top5_share * 100:.1f}% of first-hop hits "
            f"(threshold > {FAIL_TOP5_SHARE * 100:.0f}% — geography signal is "
            "dominated by a small set of peers, not the publisher's location)"
        )
    else:
        verdict = "PASS"
        reason = (
            f"top-5 peers account for {top5_share * 100:.1f}% of first-hop hits "
            f"(threshold > {FAIL_TOP5_SHARE * 100:.0f}% to fail — peer distribution "
            "is healthy)"
        )

    return DominanceReport(
        total_txs=total_txs,
        total_first_hop_hits=total_hits,
        top_peers=top_peers,
        top5_share=top5_share,
        verdict=verdict,
        verdict_reason=reason,
    )


def _format_report(report: DominanceReport, top_n: int = 10) -> str:
    lines: list[str] = []
    lines.append("Peer dominance — top first-hop peers across all observed txs")
    lines.append("=" * 78)
    lines.append(f"  txs with ≥1 first-hop peer:  {report.total_txs}")
    lines.append(f"  total first-hop hits:        {report.total_first_hop_hits}")
    lines.append("")
    lines.append(f"Top peers (up to {top_n})")
    lines.append("-" * 78)
    if not report.top_peers:
        lines.append("  (no peers observed)")
    else:
        for i, p in enumerate(report.top_peers, 1):
            lines.append(
                f"  {i:>2}. {p.enode[:60]:<62} {p.hits:>4} hits ({p.share * 100:>5.1f}%)"
            )
    lines.append("")
    lines.append("Verdict (§5 fail signal)")
    lines.append("=" * 78)
    lines.append(f"  FAIL threshold: top-5 share > {FAIL_TOP5_SHARE * 100:.0f}%")
    lines.append(f"  Top-5 share:    {report.top5_share * 100:.1f}%")
    lines.append("")
    lines.append(f"  RESULT: {report.verdict}")
    lines.append(f"  Reason: {report.verdict_reason}")
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Phase 1 §5 peer-dominance fail-signal check"
    )
    parser.add_argument("db_path", type=Path, help="Path to media-auth.db (SqliteLedger)")
    parser.add_argument(
        "--window-ms",
        type=int,
        default=500,
        help="First-hop window in milliseconds (default 500)",
    )
    parser.add_argument(
        "--top", type=int, default=10, help="How many top peers to show (default 10)"
    )
    args = parser.parse_args(argv)

    if not args.db_path.exists():
        print(f"ERROR: {args.db_path} not found", file=sys.stderr)
        return 2

    ledger = SqliteLedger(args.db_path)
    try:
        report = compute_dominance(ledger, window_ms=args.window_ms, top_n=args.top)
    finally:
        ledger.close()

    print(_format_report(report, top_n=args.top))
    return 0 if report.verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
