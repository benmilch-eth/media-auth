"""Unit tests for tools.vpn_distinguishability."""
from __future__ import annotations

import pytest

from tools.vpn_distinguishability import (
    PASS_DELTA_THRESHOLD_KM,
    PASS_FRACTION,
    SOFT_PASS_FRACTION,
    compute_distinguishability,
)
from tools.tests.fixtures import (
    CLIFTON_LAT,
    CLIFTON_LON,
    FRANKFURT_LAT,
    FRANKFURT_LON,
    scenario_vpn_distinguishable_pass,
    scenario_vpn_indistinguishable_fail,
    _run,
)


def test_clean_vpn_pairs_yield_pass():
    runs = scenario_vpn_distinguishable_pass()
    report = compute_distinguishability(runs)
    assert report.n_measurable == 5
    assert report.n_distinguishable == 5
    assert report.fraction_distinguishable == 1.0
    assert report.verdict == "PASS"


def test_indistinguishable_pairs_yield_fail():
    """Centroids barely move between direct/VPN — listener bias dominates."""
    runs = scenario_vpn_indistinguishable_fail()
    report = compute_distinguishability(runs)
    assert report.n_measurable == 5
    assert report.n_distinguishable == 0
    assert report.fraction_distinguishable == 0.0
    assert report.verdict == "FAIL"


def test_mixed_pairs_at_soft_pass_threshold():
    """7 distinguishable pairs out of 10 (70%) → SOFT_PASS."""
    distinguishable = [
        _make_pair(f"sp-good-{i}", direct_at=(CLIFTON_LAT, CLIFTON_LON), vpn_at=(FRANKFURT_LAT, FRANKFURT_LON))
        for i in range(7)
    ]
    indistinguishable = [
        _make_pair(f"sp-bad-{i}", direct_at=(CLIFTON_LAT, CLIFTON_LON), vpn_at=(CLIFTON_LAT + 0.5, CLIFTON_LON + 0.5))
        for i in range(3)
    ]
    runs: list = []
    for direct, vpn in distinguishable + indistinguishable:
        runs.extend([direct, vpn])

    report = compute_distinguishability(runs)
    assert report.n_measurable == 10
    assert report.fraction_distinguishable == pytest.approx(0.70, abs=0.01)
    assert report.verdict == "SOFT_PASS"


def test_mixed_pairs_below_soft_pass_threshold():
    """5 of 10 pairs distinguishable (50%) → FAIL."""
    runs: list = []
    for i in range(5):
        d, v = _make_pair(f"f-good-{i}", direct_at=(CLIFTON_LAT, CLIFTON_LON), vpn_at=(FRANKFURT_LAT, FRANKFURT_LON))
        runs.extend([d, v])
    for i in range(5):
        d, v = _make_pair(f"f-bad-{i}", direct_at=(CLIFTON_LAT, CLIFTON_LON), vpn_at=(CLIFTON_LAT + 0.5, CLIFTON_LON + 0.5))
        runs.extend([d, v])
    report = compute_distinguishability(runs)
    assert report.fraction_distinguishable == pytest.approx(0.50, abs=0.01)
    assert report.verdict == "FAIL"


def test_unpaired_runs_ignored():
    """Runs without run_id_pair are dropped from the analysis."""
    runs = scenario_vpn_distinguishable_pass()
    runs.append(
        _run(
            run_id="orphan",
            listener_id="ben-laptop",
            publisher_via="direct",
            truth_lat=CLIFTON_LAT,
            truth_lon=CLIFTON_LON,
            truth_label="Clifton NJ",
            centroid_lat=CLIFTON_LAT,
            centroid_lon=CLIFTON_LON,
        )
    )
    report = compute_distinguishability(runs)
    assert report.n_measurable == 5  # orphan didn't add to the count


def test_pair_with_one_member_unmeasurable():
    """If one of the two pair members has no centroid, the pair is
    marked unmeasurable and excluded from the verdict denominator."""
    direct, vpn = _make_pair(
        "p1",
        direct_at=(CLIFTON_LAT, CLIFTON_LON),
        vpn_at=(FRANKFURT_LAT, FRANKFURT_LON),
    )
    # Wipe vpn's centroid
    vpn.centroid_lat = None
    vpn.centroid_lon = None
    vpn.confidence = "unknown"
    report = compute_distinguishability([direct, vpn])
    assert report.n_measurable == 0
    assert report.verdict == "FAIL"
    assert any(not p.measurable for p in report.pairs)


def test_pair_with_three_members_skipped():
    """run_id_pair with 3 records is ambiguous — skip it. The schema
    convention is exactly two members per pair."""
    pair_id = "triple"
    triple = [
        _run(
            run_id=f"triple-{i}",
            listener_id="ben-laptop",
            publisher_via=via,
            truth_lat=CLIFTON_LAT,
            truth_lon=CLIFTON_LON,
            truth_label="Clifton NJ",
            centroid_lat=CLIFTON_LAT,
            centroid_lon=CLIFTON_LON,
            pair=pair_id,
        )
        for i, via in enumerate(["direct", "vpn-frankfurt", "tor"])
    ]
    report = compute_distinguishability(triple)
    assert report.n_measurable == 0


def test_no_pairs_at_all_yields_fail():
    report = compute_distinguishability([])
    assert report.verdict == "FAIL"
    assert report.n_measurable == 0
    assert "no measurable pairs" in report.verdict_reason


def test_pass_threshold_constant_matches_spec():
    """Pin the threshold to the spec; if someone changes it, the test fails."""
    assert PASS_DELTA_THRESHOLD_KM == 1500.0
    assert PASS_FRACTION == 0.80
    assert SOFT_PASS_FRACTION == 0.60


# --------------------------------------------------------------------------
# Test helper
# --------------------------------------------------------------------------


def _make_pair(pair_id: str, direct_at, vpn_at):
    direct = _run(
        run_id=f"{pair_id}-direct",
        listener_id="ben-laptop",
        publisher_via="direct",
        truth_lat=CLIFTON_LAT,
        truth_lon=CLIFTON_LON,
        truth_label="Clifton NJ",
        centroid_lat=direct_at[0],
        centroid_lon=direct_at[1],
        pair=pair_id,
    )
    vpn = _run(
        run_id=f"{pair_id}-vpn",
        listener_id="ben-laptop",
        publisher_via="vpn-frankfurt",
        truth_lat=CLIFTON_LAT,
        truth_lon=CLIFTON_LON,
        truth_label="Clifton NJ",
        centroid_lat=vpn_at[0],
        centroid_lon=vpn_at[1],
        pair=pair_id,
    )
    return direct, vpn
