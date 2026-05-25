"""Unit tests for tools.runs_schema — the JSONL contract."""
from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from tools.runs_schema import RunRecord, append_run, iter_runs, load_runs, write_runs


def _minimal_kwargs(**overrides):
    base = dict(
        run_id="r-001",
        publisher_truth_lat=40.86,
        publisher_truth_lon=-74.16,
        publisher_truth_label="Clifton NJ",
        publisher_via="direct",
        tx_hash="0x" + "ab" * 32,
        broadcast_at_unix=1700000000,
        listener_id="ben-laptop",
        first_hop_count=5,
        confidence="high",
    )
    base.update(overrides)
    return base


def test_minimal_run_record_validates():
    r = RunRecord(**_minimal_kwargs())
    assert r.run_id == "r-001"
    assert r.run_id_pair is None
    assert r.self_loop_detected is False
    assert r.centroid_lat is None


def test_run_record_with_full_optional_fields():
    r = RunRecord(
        **_minimal_kwargs(
            run_id_pair="pair-1",
            centroid_lat=41.0,
            centroid_lon=-74.5,
            spread_km=420.0,
            self_loop_detected=False,
            raw_peers_csv_path="data/runs/r-001.csv",
        )
    )
    assert r.run_id_pair == "pair-1"
    assert r.spread_km == pytest.approx(420.0)


def test_invalid_publisher_via_rejected():
    with pytest.raises(ValidationError):
        RunRecord(**_minimal_kwargs(publisher_via="not-a-real-via"))


def test_invalid_confidence_rejected():
    with pytest.raises(ValidationError):
        RunRecord(**_minimal_kwargs(confidence="extreme"))


def test_missing_required_field_rejected():
    kw = _minimal_kwargs()
    del kw["tx_hash"]
    with pytest.raises(ValidationError):
        RunRecord(**kw)


def test_load_runs_skips_empty_lines_and_comments(tmp_path):
    path = tmp_path / "runs.jsonl"
    record_json = RunRecord(**_minimal_kwargs()).model_dump_json()
    path.write_text(
        "# this is a comment\n"
        "\n"
        f"{record_json}\n"
        "   \n"
        f"{record_json}\n",
        encoding="utf-8",
    )
    runs = load_runs(path)
    assert len(runs) == 2


def test_load_runs_collects_validation_errors(tmp_path):
    path = tmp_path / "runs.jsonl"
    good = RunRecord(**_minimal_kwargs()).model_dump_json()
    bad = json.dumps({"run_id": "x"})  # missing required fields
    path.write_text(f"{good}\n{bad}\n{good}\n", encoding="utf-8")

    errors = []
    runs = load_runs(
        path,
        on_error=lambda lineno, msg, raw: errors.append((lineno, msg)),
    )
    assert len(runs) == 2
    assert len(errors) == 1
    assert errors[0][0] == 2  # the bad line is line 2


def test_iter_runs_propagates_validation_errors(tmp_path):
    path = tmp_path / "runs.jsonl"
    bad = json.dumps({"run_id": "x"})
    path.write_text(f"{bad}\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        list(iter_runs(path))


def test_append_run_creates_and_grows(tmp_path):
    path = tmp_path / "runs.jsonl"
    r1 = RunRecord(**_minimal_kwargs(run_id="a"))
    r2 = RunRecord(**_minimal_kwargs(run_id="b"))
    append_run(path, r1)
    append_run(path, r2)
    runs = load_runs(path)
    assert [r.run_id for r in runs] == ["a", "b"]


def test_write_runs_overwrites(tmp_path):
    path = tmp_path / "runs.jsonl"
    write_runs(path, [RunRecord(**_minimal_kwargs(run_id="orig"))])
    write_runs(path, [RunRecord(**_minimal_kwargs(run_id="new"))])
    runs = load_runs(path)
    assert [r.run_id for r in runs] == ["new"]


def test_record_roundtrips_through_json(tmp_path):
    """Serializing then deserializing should preserve all fields,
    including None values for optional ones."""
    original = RunRecord(
        **_minimal_kwargs(
            run_id_pair=None,
            centroid_lat=None,
            spread_km=None,
        )
    )
    path = tmp_path / "rt.jsonl"
    write_runs(path, [original])
    [reloaded] = load_runs(path)
    assert reloaded == original
