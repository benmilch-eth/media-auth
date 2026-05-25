"""runs_schema.py — Single source of truth for the runs.jsonl line shape.

Every Phase 1 measurement script imports from here. The schema lives in
ONE file so that a post-SSD discovery of "the actual data shape differs"
is a one-file edit and the tools follow. Resist the temptation to inline
duplicate field-name strings in each tool.

See docs/prototype-scope-v1.md §5 for the original schema definition.

============================================================================
WHAT EACH RECORD REPRESENTS
============================================================================

One line per (run, listener) pair. A "run" is one Phase 1 broadcast Ben
performs (NJ direct, NJ via VPN, NJ via Tor, friend in TLV, etc.). Each
listener that observes the broadcast emits one record. So a single
broadcast with two listeners (Ben's laptop + Hetzner Frankfurt) produces
two records.

run_id_pair groups paired runs (e.g., "publisher_truth=Clifton NJ" with
publisher_via=direct paired with the same publisher via vpn-frankfurt) so
the VPN distinguishability tool can compute the delta between matched
runs. None / empty for unpaired runs.

publisher_truth_lat / publisher_truth_lon / publisher_truth_label record
the GROUND TRUTH — where Ben actually was when he broadcast. The whole
calibration question is: how close to this does the listener's centroid
land?

centroid_lat / centroid_lon / spread_km / confidence record what the
listener computed. None for centroid_lat/lon/spread when no peers had
geo (confidence will be "unknown" in that case).

============================================================================
PRODUCERS AND CONSUMERS
============================================================================

PRODUCED BY: a small experiment-runner script (not in this repo yet) that
takes (run_id, publisher_truth_*, publisher_via) as input, hits the
listener's /report/{tx_hash} endpoint after broadcast, transforms the
GeoReport into a RunRecord, and appends to runs.jsonl. Producer not built
yet because it can't be exercised until SSD + Sepolia listener exist.

CONSUMED BY:
  - measure_centroid_accuracy.py — does the centroid match the truth?
  - peer_dominance.py — reads SQLite directly, NOT runs.jsonl
  - vpn_distinguishability.py — pairs runs by run_id_pair, computes delta
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable, Iterator, Literal, Optional

from pydantic import BaseModel, Field, ValidationError


# Enum-like Literal types — extend as new vias come online
PublisherVia = Literal[
    "direct",            # Ben on his home network, no tunnel
    "vpn-frankfurt",     # WireGuard to Hetzner Frankfurt VPS
    "vpn-other",         # any other VPN endpoint (annotate in publisher_truth_label)
    "tor",               # Tor network
    "rpc-laundered",     # broadcast via public RPC (Alchemy/Infura) — Experiment D
]

ConfidenceLabel = Literal["high", "medium", "low", "unknown"]


class RunRecord(BaseModel):
    """One observation: how listener X scored Phase 1 broadcast Y."""

    # Identity
    run_id: str = Field(..., description="Unique run identifier; e.g., '2026-05-09-01'")
    run_id_pair: Optional[str] = Field(
        default=None,
        description="Pair grouping for VPN-distinguishability comparisons. "
        "None for unpaired runs.",
    )

    # Ground truth — where the publisher actually was
    publisher_truth_lat: float
    publisher_truth_lon: float
    publisher_truth_label: str = Field(..., description="Human-readable, e.g. 'Clifton NJ'")
    publisher_via: PublisherVia

    # The on-chain artifact
    tx_hash: str = Field(..., description="0x-prefixed 32-byte hex")
    broadcast_at_unix: int

    # The observer
    listener_id: str = Field(..., description="e.g., 'ben-laptop' or 'hetzner-fra1'")

    # The observation (what the listener computed)
    first_hop_count: int
    centroid_lat: Optional[float] = None
    centroid_lon: Optional[float] = None
    spread_km: Optional[float] = None
    confidence: ConfidenceLabel
    self_loop_detected: bool = False

    # Provenance — pointer to the per-run raw peer announcements CSV.
    # Optional: not every producer will write the CSV.
    raw_peers_csv_path: Optional[str] = None


# --------------------------------------------------------------------------
# Loaders
# --------------------------------------------------------------------------


def iter_runs(path: Path | str) -> Iterator[RunRecord]:
    """Stream RunRecord objects from a JSONL file.

    Lines that fail validation are reported via the error_handler argument
    of load_runs(); when calling iter_runs() directly, validation errors
    propagate. Use load_runs() for the lenient loader.
    """
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            yield RunRecord.model_validate_json(line)


def load_runs(
    path: Path | str,
    on_error: Optional[callable] = None,
) -> list[RunRecord]:
    """Lenient loader: skip lines that fail validation. Reports each
    validation error via on_error(lineno, message, raw_line) if provided.

    Returns the list of successfully-parsed records.
    """
    runs: list[RunRecord] = []
    with open(path, encoding="utf-8") as f:
        for lineno, line in enumerate(f, 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            try:
                runs.append(RunRecord.model_validate_json(stripped))
            except ValidationError as exc:
                if on_error is not None:
                    on_error(lineno, str(exc), stripped)
    return runs


# --------------------------------------------------------------------------
# Writers (used by the eventual experiment-runner producer)
# --------------------------------------------------------------------------


def append_run(path: Path | str, run: RunRecord) -> None:
    """Append one record to runs.jsonl. Creates the file if absent."""
    with open(path, "a", encoding="utf-8") as f:
        f.write(run.model_dump_json() + "\n")


def write_runs(path: Path | str, runs: Iterable[RunRecord]) -> None:
    """Overwrite the file with the supplied runs. Mainly for tests."""
    with open(path, "w", encoding="utf-8") as f:
        for run in runs:
            f.write(run.model_dump_json() + "\n")
