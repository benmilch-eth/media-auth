"""measure_centroid_accuracy.py — Phase 1 §5 pass/fail verdict on
centroid accuracy.

Reads runs.jsonl, computes haversine distance between each run's
listener-computed centroid and the ground-truth publisher coordinates,
prints stats grouped by (publisher_truth_label, listener_id), then
prints an explicit PASS / SOFT_PASS / FAIL verdict per
docs/prototype-scope-v1.md §5.

Usage:
    python tools/measure_centroid_accuracy.py path/to/runs.jsonl
    python tools/measure_centroid_accuracy.py path/to/runs.jsonl --csv out.csv
    python tools/measure_centroid_accuracy.py path/to/runs.jsonl --listener ben-laptop

Verdict thresholds (verbatim from prototype-scope-v1.md §5):

    PASS:      median ≤ 500 km AND p80 ≤ 500 km, computed independently
               for each listener vantage point, on direct-mode runs only

    SOFT PASS: median ≤ 1000 km on direct-mode runs (relaxed resolution
               but still consistent enough to surface confidence labels)

    FAIL:      anything else, including no usable runs

VPN runs (publisher_via != "direct") are EXCLUDED from this verdict — they
test a different question (is the centroid sensitive to the broadcast
endpoint, not the publisher's claimed location). vpn_distinguishability.py
handles those.
"""
from __future__ import annotations

import argparse
import csv
import math
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Optional

# tools/ is a sibling of listener/ — both need to be importable.
# conftest.py handles this for pytest; for CLI use, fall back to manipulating
# sys.path so this script runs from the repo root.
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT / "listener") not in sys.path:
    sys.path.insert(0, str(_ROOT / "listener"))
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from listener.geoip import GeoPoint  # noqa: E402
from listener.peers import haversine_km  # noqa: E402
from tools.runs_schema import RunRecord, load_runs  # noqa: E402


# Verdict thresholds — these mirror peers.HIGH_MAX_SPREAD_KM etc., but
# they're DIFFERENT thresholds (centroid-truth distance, not cluster
# spread) so they live here, not in peers.py.
PASS_MEDIAN_KM = 500.0
PASS_P80_KM = 500.0
SOFT_PASS_MEDIAN_KM = 1000.0


Verdict = Literal["PASS", "SOFT_PASS", "FAIL"]


@dataclass
class GroupStats:
    """Distance stats for one (publisher_truth_label, listener_id, publisher_via) group."""

    publisher_truth_label: str
    listener_id: str
    publisher_via: str
    n_runs: int = 0
    n_with_centroid: int = 0
    distances_km: list[float] = field(default_factory=list)

    @property
    def median_km(self) -> Optional[float]:
        if not self.distances_km:
            return None
        return statistics.median(self.distances_km)

    @property
    def p80_km(self) -> Optional[float]:
        return percentile(self.distances_km, 80) if self.distances_km else None

    @property
    def mean_km(self) -> Optional[float]:
        if not self.distances_km:
            return None
        return statistics.fmean(self.distances_km)


@dataclass
class AccuracyReport:
    groups: list[GroupStats]
    verdict: Verdict
    verdict_reason: str


# --------------------------------------------------------------------------
# Math helpers
# --------------------------------------------------------------------------


def percentile(values: list[float], p: float) -> Optional[float]:
    """Linear-interpolated percentile. p in [0, 100]. None for empty."""
    if not values:
        return None
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    k = (len(s) - 1) * (p / 100.0)
    f = math.floor(k)
    c = k - f
    if f + 1 < len(s):
        return s[f] + c * (s[f + 1] - s[f])
    return s[f]


def distance_to_truth(run: RunRecord) -> Optional[float]:
    """Haversine between run's centroid and its ground truth.
    None if the run had no centroid (no peers with geo)."""
    if run.centroid_lat is None or run.centroid_lon is None:
        return None
    truth = GeoPoint(run.publisher_truth_lat, run.publisher_truth_lon, "", None)
    centroid = GeoPoint(run.centroid_lat, run.centroid_lon, "", None)
    return haversine_km(truth, centroid)


# --------------------------------------------------------------------------
# Aggregation + verdict
# --------------------------------------------------------------------------


def aggregate(
    runs: list[RunRecord],
    listener_filter: Optional[str] = None,
) -> list[GroupStats]:
    """Group by (publisher_truth_label, listener_id, publisher_via), compute
    per-group distances. Returns one GroupStats per group, sorted by group key."""
    if listener_filter is not None:
        runs = [r for r in runs if r.listener_id == listener_filter]

    grouped: dict[tuple[str, str, str], GroupStats] = {}
    for run in runs:
        key = (run.publisher_truth_label, run.listener_id, run.publisher_via)
        if key not in grouped:
            grouped[key] = GroupStats(
                publisher_truth_label=run.publisher_truth_label,
                listener_id=run.listener_id,
                publisher_via=run.publisher_via,
            )
        g = grouped[key]
        g.n_runs += 1
        d = distance_to_truth(run)
        if d is not None:
            g.n_with_centroid += 1
            g.distances_km.append(d)

    return sorted(grouped.values(), key=lambda g: (g.listener_id, g.publisher_truth_label, g.publisher_via))


def compute_verdict(groups: list[GroupStats]) -> tuple[Verdict, str]:
    """Apply §5 thresholds. Verdict considers ONLY direct-mode runs."""
    direct_groups = [g for g in groups if g.publisher_via == "direct" and g.distances_km]
    if not direct_groups:
        return "FAIL", "no direct-mode runs with centroids — cannot evaluate"

    all_pass = True
    soft_pass = True
    failures: list[str] = []

    for g in direct_groups:
        median = g.median_km
        p80 = g.p80_km
        # Both must be well-defined to evaluate
        if median is None or p80 is None:
            all_pass = False
            soft_pass = False
            failures.append(f"  {g.listener_id}/{g.publisher_truth_label}: empty distances")
            continue

        if median > PASS_MEDIAN_KM or p80 > PASS_P80_KM:
            all_pass = False
        if median > SOFT_PASS_MEDIAN_KM:
            soft_pass = False
            failures.append(
                f"  {g.listener_id}/{g.publisher_truth_label}: median={median:.0f} km "
                f"(soft-pass cap {SOFT_PASS_MEDIAN_KM:.0f})"
            )

    if all_pass:
        return "PASS", "all direct-mode groups within median ≤ 500 km AND p80 ≤ 500 km"
    if soft_pass:
        return "SOFT_PASS", (
            f"all direct-mode groups within median ≤ {SOFT_PASS_MEDIAN_KM:.0f} km, "
            f"but at least one exceeded the strict 500 km cap"
        )
    reasons = "\n".join(failures)
    return "FAIL", f"one or more direct-mode groups exceeded the soft-pass cap:\n{reasons}"


def measure(
    runs: list[RunRecord],
    listener_filter: Optional[str] = None,
) -> AccuracyReport:
    groups = aggregate(runs, listener_filter)
    verdict, reason = compute_verdict(groups)
    return AccuracyReport(groups=groups, verdict=verdict, verdict_reason=reason)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def _format_report(report: AccuracyReport) -> str:
    lines: list[str] = []
    lines.append("Centroid accuracy — per-group distances (km)")
    lines.append("=" * 78)
    lines.append(
        f"{'listener':<18} {'truth_label':<16} {'via':<14} "
        f"{'n':>3} {'with_geo':>9} {'median':>9} {'p80':>9} {'mean':>9}"
    )
    lines.append("-" * 78)
    for g in report.groups:
        lines.append(
            f"{g.listener_id:<18} {g.publisher_truth_label:<16} {g.publisher_via:<14} "
            f"{g.n_runs:>3} {g.n_with_centroid:>9} "
            f"{_fmt(g.median_km):>9} {_fmt(g.p80_km):>9} {_fmt(g.mean_km):>9}"
        )
    lines.append("-" * 78)
    lines.append("")
    lines.append("Verdict (§5 thresholds — direct-mode runs only)")
    lines.append("=" * 78)
    lines.append(f"  PASS thresholds:      median ≤ {PASS_MEDIAN_KM:.0f} km AND p80 ≤ {PASS_P80_KM:.0f} km")
    lines.append(f"  SOFT_PASS threshold:  median ≤ {SOFT_PASS_MEDIAN_KM:.0f} km")
    lines.append("")
    lines.append(f"  RESULT: {report.verdict}")
    lines.append(f"  Reason: {report.verdict_reason}")
    return "\n".join(lines)


def _fmt(x: Optional[float]) -> str:
    return "—" if x is None else f"{x:.0f}"


def _write_csv(path: Path, report: AccuracyReport) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "listener_id",
                "publisher_truth_label",
                "publisher_via",
                "n_runs",
                "n_with_centroid",
                "median_km",
                "p80_km",
                "mean_km",
            ]
        )
        for g in report.groups:
            w.writerow(
                [
                    g.listener_id,
                    g.publisher_truth_label,
                    g.publisher_via,
                    g.n_runs,
                    g.n_with_centroid,
                    g.median_km,
                    g.p80_km,
                    g.mean_km,
                ]
            )


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Phase 1 §5 centroid-accuracy verdict from runs.jsonl"
    )
    parser.add_argument("runs_path", type=Path, help="Path to runs.jsonl")
    parser.add_argument(
        "--csv", type=Path, default=None, help="Optional CSV output path"
    )
    parser.add_argument(
        "--listener",
        type=str,
        default=None,
        help="Filter to one listener_id (e.g., ben-laptop)",
    )
    args = parser.parse_args(argv)

    if not args.runs_path.exists():
        print(f"ERROR: {args.runs_path} not found", file=sys.stderr)
        return 2

    errors: list[str] = []
    runs = load_runs(
        args.runs_path,
        on_error=lambda lineno, msg, raw: errors.append(f"line {lineno}: {msg}"),
    )
    if errors:
        print(f"WARNING: {len(errors)} runs.jsonl line(s) failed validation:", file=sys.stderr)
        for e in errors[:5]:
            print(f"  {e}", file=sys.stderr)

    if not runs:
        print("ERROR: no valid runs in input", file=sys.stderr)
        return 2

    report = measure(runs, listener_filter=args.listener)
    print(_format_report(report))

    if args.csv is not None:
        _write_csv(args.csv, report)
        print(f"\nCSV written to {args.csv}")

    # Exit code reflects the verdict so this can gate CI / scripts.
    return {"PASS": 0, "SOFT_PASS": 0, "FAIL": 1}[report.verdict]


if __name__ == "__main__":
    sys.exit(main())
