"""Unit tests for tools.measure_centroid_accuracy.

Adversarial scenarios per the user's tools/ constraint #2:
  - clean PASS for direct NJ broadcasts (centroids ~50 km from truth)
  - SOFT_PASS for Helsinki↔Frankfurt boundary (centroids ~700 km from truth)
  - mixed scenario forcing FAIL (one group well over the soft cap)
  - VPN runs excluded from verdict (only direct mode counts)
  - empty input → FAIL
"""
from __future__ import annotations

import pytest

from tools.measure_centroid_accuracy import (
    PASS_MEDIAN_KM,
    SOFT_PASS_MEDIAN_KM,
    aggregate,
    compute_verdict,
    distance_to_truth,
    measure,
    percentile,
)
from tools.tests.fixtures import (
    CLIFTON_LAT,
    CLIFTON_LON,
    FRANKFURT_LAT,
    FRANKFURT_LON,
    SINGAPORE_LAT,
    SINGAPORE_LON,
    scenario_clean_nj_pass,
    scenario_helsinki_frankfurt_soft_pass,
    scenario_vpn_distinguishable_pass,
    _run,
)


# --------------------------------------------------------------------------
# percentile() math
# --------------------------------------------------------------------------


def test_percentile_empty_returns_none():
    assert percentile([], 80) is None


def test_percentile_single_value():
    assert percentile([42.0], 80) == 42.0


def test_percentile_p80_of_known_distribution():
    # 5 values: [10, 20, 30, 40, 50]. P80 by linear interpolation:
    # k = (5-1) * 0.8 = 3.2 → s[3] + 0.2 * (s[4] - s[3]) = 40 + 0.2*10 = 42.
    assert percentile([10, 20, 30, 40, 50], 80) == pytest.approx(42.0)


def test_percentile_p50_equals_median():
    vals = [10, 30, 50, 70, 90]
    assert percentile(vals, 50) == 50


# --------------------------------------------------------------------------
# distance_to_truth()
# --------------------------------------------------------------------------


def test_distance_zero_when_centroid_matches_truth():
    run = _run(
        run_id="t-1",
        listener_id="ben-laptop",
        publisher_via="direct",
        truth_lat=CLIFTON_LAT,
        truth_lon=CLIFTON_LON,
        truth_label="Clifton NJ",
        centroid_lat=CLIFTON_LAT,
        centroid_lon=CLIFTON_LON,
    )
    assert distance_to_truth(run) == pytest.approx(0.0, abs=0.01)


def test_distance_none_when_no_centroid():
    run = _run(
        run_id="t-2",
        listener_id="ben-laptop",
        publisher_via="direct",
        truth_lat=CLIFTON_LAT,
        truth_lon=CLIFTON_LON,
        truth_label="Clifton NJ",
        centroid_lat=None,
        centroid_lon=None,
        confidence="unknown",
    )
    assert distance_to_truth(run) is None


def test_distance_clifton_to_frankfurt_known_value():
    run = _run(
        run_id="t-3",
        listener_id="ben-laptop",
        publisher_via="vpn-frankfurt",
        truth_lat=CLIFTON_LAT,
        truth_lon=CLIFTON_LON,
        truth_label="Clifton NJ",
        centroid_lat=FRANKFURT_LAT,
        centroid_lon=FRANKFURT_LON,
    )
    d = distance_to_truth(run)
    # Clifton ↔ Frankfurt ≈ 6230 km
    assert d is not None
    assert 6100 < d < 6400


# --------------------------------------------------------------------------
# Adversarial scenario A: clean PASS
# --------------------------------------------------------------------------


def test_clean_nj_scenario_yields_pass():
    runs = scenario_clean_nj_pass()
    report = measure(runs)
    assert report.verdict == "PASS"
    # And the per-group stats should reflect tight centroids
    nj_group = next(g for g in report.groups if g.publisher_truth_label == "Clifton NJ")
    assert nj_group.median_km is not None
    assert nj_group.median_km < PASS_MEDIAN_KM
    assert nj_group.p80_km is not None
    assert nj_group.p80_km < PASS_MEDIAN_KM


# --------------------------------------------------------------------------
# Adversarial scenario B: SOFT_PASS at the Helsinki↔Frankfurt boundary
# --------------------------------------------------------------------------


def test_helsinki_frankfurt_scenario_yields_soft_pass():
    """Ground truth = Frankfurt; centroid at the (Frankfurt+Berlin+Helsinki)/3
    centroid, which is ~700 km from Frankfurt itself. Median > 500 km,
    median < 1000 km → SOFT_PASS."""
    runs = scenario_helsinki_frankfurt_soft_pass()
    report = measure(runs)
    assert report.verdict == "SOFT_PASS"
    fra_group = next(
        g
        for g in report.groups
        if g.publisher_truth_label == "Frankfurt DE" and g.publisher_via == "direct"
    )
    assert fra_group.median_km is not None
    assert fra_group.median_km > PASS_MEDIAN_KM
    assert fra_group.median_km < SOFT_PASS_MEDIAN_KM


# --------------------------------------------------------------------------
# Adversarial scenario C: forcing FAIL with one wildly-off group
# --------------------------------------------------------------------------


def test_one_group_over_soft_cap_yields_fail():
    """One direct-mode group has centroids in Singapore while truth is
    Clifton — distance ~15000 km, well over soft-pass cap."""
    runs = [
        _run(
            run_id=f"broken-{i:02d}",
            listener_id="ben-laptop",
            publisher_via="direct",
            truth_lat=CLIFTON_LAT,
            truth_lon=CLIFTON_LON,
            truth_label="Clifton NJ",
            centroid_lat=SINGAPORE_LAT,
            centroid_lon=SINGAPORE_LON,
            confidence="low",
        )
        for i in range(3)
    ]
    report = measure(runs)
    assert report.verdict == "FAIL"
    assert "soft-pass" in report.verdict_reason.lower()


# --------------------------------------------------------------------------
# VPN runs are EXCLUDED from the verdict
# --------------------------------------------------------------------------


def test_verdict_ignores_vpn_runs_even_if_centroid_is_far():
    """VPN-via-Frankfurt runs have centroids in Frankfurt while truth is
    Clifton (~6200 km). compute_verdict() should NOT count these — they
    are testing distinguishability, not accuracy."""
    runs = scenario_vpn_distinguishable_pass()
    # All ten runs share truth=Clifton. The VPN half has centroids at
    # Frankfurt; the direct half has tight NJ centroids. Verdict should
    # be PASS based ONLY on the direct half.
    report = measure(runs)
    assert report.verdict == "PASS"

    # Confirm both groups appear in the per-group stats (we're not
    # filtering them out of the report — just out of the verdict)
    publisher_vias = {g.publisher_via for g in report.groups}
    assert "direct" in publisher_vias
    assert "vpn-frankfurt" in publisher_vias


# --------------------------------------------------------------------------
# Empty / no-direct-runs cases
# --------------------------------------------------------------------------


def test_empty_runs_yields_fail():
    report = measure([])
    assert report.verdict == "FAIL"
    assert "no direct-mode" in report.verdict_reason


def test_only_vpn_runs_yields_fail():
    runs = [
        _run(
            run_id=f"vpn-only-{i:02d}",
            listener_id="ben-laptop",
            publisher_via="vpn-frankfurt",
            truth_lat=CLIFTON_LAT,
            truth_lon=CLIFTON_LON,
            truth_label="Clifton NJ",
            centroid_lat=FRANKFURT_LAT,
            centroid_lon=FRANKFURT_LON,
        )
        for i in range(3)
    ]
    report = measure(runs)
    assert report.verdict == "FAIL"


# --------------------------------------------------------------------------
# Listener filter
# --------------------------------------------------------------------------


def test_listener_filter_restricts_to_one_vantage():
    runs = scenario_clean_nj_pass()
    runs.append(
        _run(
            run_id="hetzner-noise",
            listener_id="hetzner-fra1",
            publisher_via="direct",
            truth_lat=CLIFTON_LAT,
            truth_lon=CLIFTON_LON,
            truth_label="Clifton NJ",
            centroid_lat=SINGAPORE_LAT,  # nonsense — should NOT affect ben-laptop verdict
            centroid_lon=SINGAPORE_LON,
        )
    )
    report = measure(runs, listener_filter="ben-laptop")
    assert report.verdict == "PASS"
    listener_ids = {g.listener_id for g in report.groups}
    assert listener_ids == {"ben-laptop"}


# --------------------------------------------------------------------------
# Aggregation grouping
# --------------------------------------------------------------------------


def test_aggregate_groups_by_three_axes():
    """(label, listener_id, via) is the group key — distinct combinations
    produce distinct rows."""
    runs = scenario_vpn_distinguishable_pass()
    groups = aggregate(runs)
    keys = {(g.publisher_truth_label, g.listener_id, g.publisher_via) for g in groups}
    assert ("Clifton NJ", "ben-laptop", "direct") in keys
    assert ("Clifton NJ", "ben-laptop", "vpn-frankfurt") in keys


def test_aggregate_counts_n_runs_and_n_with_centroid():
    """Runs without centroids are counted in n_runs but excluded from
    n_with_centroid."""
    runs = [
        _run(
            run_id="with-1",
            listener_id="ben",
            publisher_via="direct",
            truth_lat=CLIFTON_LAT,
            truth_lon=CLIFTON_LON,
            truth_label="Clifton NJ",
            centroid_lat=CLIFTON_LAT,
            centroid_lon=CLIFTON_LON,
        ),
        _run(
            run_id="without-1",
            listener_id="ben",
            publisher_via="direct",
            truth_lat=CLIFTON_LAT,
            truth_lon=CLIFTON_LON,
            truth_label="Clifton NJ",
            centroid_lat=None,
            centroid_lon=None,
            confidence="unknown",
        ),
    ]
    [g] = aggregate(runs)
    assert g.n_runs == 2
    assert g.n_with_centroid == 1


# --------------------------------------------------------------------------
# CLI exit code
# --------------------------------------------------------------------------


def test_cli_exit_code_pass(tmp_path, capsys):
    """End-to-end CLI: PASS scenario → exit 0."""
    from tools.measure_centroid_accuracy import main
    from tools.runs_schema import write_runs

    runs_path = tmp_path / "runs.jsonl"
    write_runs(runs_path, scenario_clean_nj_pass())
    rc = main([str(runs_path)])
    captured = capsys.readouterr()
    assert "RESULT: PASS" in captured.out
    assert rc == 0


def test_cli_exit_code_fail(tmp_path, capsys):
    """End-to-end CLI: empty input → exit 2 (no valid runs)."""
    from tools.measure_centroid_accuracy import main

    runs_path = tmp_path / "empty.jsonl"
    runs_path.write_text("# only a comment\n", encoding="utf-8")
    rc = main([str(runs_path)])
    assert rc == 2
