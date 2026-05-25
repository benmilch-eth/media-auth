"""vpn_distinguishability.py — Phase 1 §5 VPN-distinguishability check.

For each pair of runs that share a run_id_pair (typically: same publisher
broadcasting once direct, once via VPN), compute the haversine delta
between the two centroids. The whole point of Phase 1 Experiment A is:
does broadcasting via VPN-Frankfurt visibly shift the centroid? If yes,
the geography signal reflects gossip topology (the project's claim);
if no, it reflects something we can't distinguish from listener bias.

Verdict (verbatim from prototype-scope-v1.md §5 + §7 Experiment A):

    PASS:      ≥ 80% of measurable pairs show centroid delta > 1500 km
               between direct vs VPN runs
    SOFT_PASS: ≥ 60% — VPN distinguishable but not as cleanly as we'd like
    FAIL:      anything below 60%

A "measurable pair" is one where BOTH members have a centroid (i.e.,
neither was self-loop / unknown / no-peers-with-geo).

Usage:
    python tools/vpn_distinguishability.py path/to/runs.jsonl
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Optional

# Make tools/ + listener/ importable when running from repo root.
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT / "listener") not in sys.path:
    sys.path.insert(0, str(_ROOT / "listener"))
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from listener.geoip import GeoPoint  # noqa: E402
from listener.peers import haversine_km  # noqa: E402
from tools.runs_schema import RunRecord, load_runs  # noqa: E402


PASS_DELTA_THRESHOLD_KM = 1500.0
PASS_FRACTION = 0.80
SOFT_PASS_FRACTION = 0.60


Verdict = Literal["PASS", "SOFT_PASS", "FAIL"]


@dataclass
class PairResult:
    pair_id: str
    member_a: RunRecord
    member_b: RunRecord
    delta_km: Optional[float]  # None if either member lacks a centroid
    measurable: bool
    distinguishable: bool       # delta > PASS_DELTA_THRESHOLD_KM


@dataclass
class DistinguishabilityReport:
    pairs: list[PairResult] = field(default_factory=list)
    n_measurable: int = 0
    n_distinguishable: int = 0
    fraction_distinguishable: float = 0.0
    verdict: Verdict = "FAIL"
    verdict_reason: str = ""


def _centroid(run: RunRecord) -> Optional[GeoPoint]:
    if run.centroid_lat is None or run.centroid_lon is None:
        return None
    return GeoPoint(run.centroid_lat, run.centroid_lon, "", None)


def compute_distinguishability(runs: list[RunRecord]) -> DistinguishabilityReport:
    """Group runs by run_id_pair, evaluate pairs of size exactly 2.

    Pairs of any other size (singletons, triplets) are skipped — the
    schema's pairing convention is "exactly two records share a
    run_id_pair, one direct and one via". Skipping is logged but
    non-fatal.
    """
    grouped: dict[str, list[RunRecord]] = defaultdict(list)
    for run in runs:
        if run.run_id_pair is None:
            continue
        grouped[run.run_id_pair].append(run)

    pair_results: list[PairResult] = []
    for pair_id, members in grouped.items():
        if len(members) != 2:
            continue
        a, b = members
        ca = _centroid(a)
        cb = _centroid(b)
        if ca is None or cb is None:
            pair_results.append(
                PairResult(
                    pair_id=pair_id,
                    member_a=a,
                    member_b=b,
                    delta_km=None,
                    measurable=False,
                    distinguishable=False,
                )
            )
            continue
        delta = haversine_km(ca, cb)
        pair_results.append(
            PairResult(
                pair_id=pair_id,
                member_a=a,
                member_b=b,
                delta_km=delta,
                measurable=True,
                distinguishable=delta > PASS_DELTA_THRESHOLD_KM,
            )
        )

    measurable = [p for p in pair_results if p.measurable]
    distinguishable = [p for p in measurable if p.distinguishable]
    n_measurable = len(measurable)
    n_distinguishable = len(distinguishable)
    fraction = (n_distinguishable / n_measurable) if n_measurable > 0 else 0.0

    verdict, reason = _verdict_from_fraction(n_measurable, fraction)

    return DistinguishabilityReport(
        pairs=pair_results,
        n_measurable=n_measurable,
        n_distinguishable=n_distinguishable,
        fraction_distinguishable=fraction,
        verdict=verdict,
        verdict_reason=reason,
    )


def _verdict_from_fraction(n_measurable: int, fraction: float) -> tuple[Verdict, str]:
    if n_measurable == 0:
        return (
            "FAIL",
            "no measurable pairs — pair runs by setting run_id_pair on matched direct/VPN broadcasts",
        )
    if fraction >= PASS_FRACTION:
        return (
            "PASS",
            f"{fraction * 100:.1f}% of measurable pairs distinguishable "
            f"(≥ {PASS_FRACTION * 100:.0f}%)",
        )
    if fraction >= SOFT_PASS_FRACTION:
        return (
            "SOFT_PASS",
            f"{fraction * 100:.1f}% distinguishable "
            f"(≥ {SOFT_PASS_FRACTION * 100:.0f}% but < {PASS_FRACTION * 100:.0f}%)",
        )
    return (
        "FAIL",
        f"{fraction * 100:.1f}% distinguishable "
        f"(< {SOFT_PASS_FRACTION * 100:.0f}% — VPN signal not reliably detected)",
    )


def _format_report(report: DistinguishabilityReport) -> str:
    lines: list[str] = []
    lines.append("VPN distinguishability — paired direct/VPN run deltas")
    lines.append("=" * 78)
    lines.append(
        f"{'pair_id':<28} {'a.via':<14} {'b.via':<14} {'delta_km':>10} {'distinguishable':>16}"
    )
    lines.append("-" * 78)
    for p in report.pairs:
        delta_str = f"{p.delta_km:.0f}" if p.delta_km is not None else "—"
        flag = "yes" if p.distinguishable else ("—" if not p.measurable else "no")
        lines.append(
            f"{p.pair_id[:26]:<28} {p.member_a.publisher_via:<14} "
            f"{p.member_b.publisher_via:<14} {delta_str:>10} {flag:>16}"
        )
    lines.append("-" * 78)
    lines.append(
        f"  measurable pairs:        {report.n_measurable}"
    )
    lines.append(
        f"  distinguishable (>{PASS_DELTA_THRESHOLD_KM:.0f} km): {report.n_distinguishable}"
    )
    lines.append(
        f"  fraction distinguishable: {report.fraction_distinguishable * 100:.1f}%"
    )
    lines.append("")
    lines.append("Verdict (§5 thresholds)")
    lines.append("=" * 78)
    lines.append(f"  PASS:      ≥ {PASS_FRACTION * 100:.0f}% pairs with delta > {PASS_DELTA_THRESHOLD_KM:.0f} km")
    lines.append(f"  SOFT_PASS: ≥ {SOFT_PASS_FRACTION * 100:.0f}%")
    lines.append("")
    lines.append(f"  RESULT: {report.verdict}")
    lines.append(f"  Reason: {report.verdict_reason}")
    return "\n".join(lines)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Phase 1 §5 VPN-distinguishability check"
    )
    parser.add_argument("runs_path", type=Path, help="Path to runs.jsonl")
    args = parser.parse_args(argv)

    if not args.runs_path.exists():
        print(f"ERROR: {args.runs_path} not found", file=sys.stderr)
        return 2

    runs = load_runs(args.runs_path)
    if not runs:
        print("ERROR: no valid runs in input", file=sys.stderr)
        return 2

    report = compute_distinguishability(runs)
    print(_format_report(report))
    return {"PASS": 0, "SOFT_PASS": 0, "FAIL": 1}[report.verdict]


if __name__ == "__main__":
    sys.exit(main())
