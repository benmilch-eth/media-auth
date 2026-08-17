# Experiments Log — Phase 1

Live results, populated as runs happen. Companion file `runs.jsonl` carries the
machine-readable per-run records that `tools/measure_centroid_accuracy.py` and
friends consume.

## Schema (`runs.jsonl`)

One line per (run, listener) pair:

```json
{
  "run_id": "2026-05-09-01",
  "run_id_pair": "2026-05-09-01_pair",
  "publisher_truth_lat": 40.86,
  "publisher_truth_lon": -74.16,
  "publisher_truth_label": "Clifton NJ",
  "publisher_via": "direct",
  "tx_hash": "0x...",
  "broadcast_at_unix": 1747776000,
  "listener_id": "ben-laptop",
  "first_hop_count": 7,
  "centroid_lat": 41.2,
  "centroid_lon": -74.5,
  "spread_km": 380,
  "confidence": "high",
  "self_loop_detected": false,
  "raw_peers_csv_path": "data/runs/2026-05-09-01_ben-laptop.csv"
}
```

`publisher_via` enum: `direct` | `vpn-frankfurt` | `tor` | `public-rpc-alchemy`

---

## Pass/fail criteria (from prototype-scope-v1.md §5)

- **Pass:** centroid within ~500 km of true location, ≥80% of runs. VPN obviously distinguishable (delta > 1500 km).
- **Soft pass:** ~1000 km accuracy, consistent enough to label confidence high/medium/low.
- **Fail:** top-5 peers cover >60% of first-hop hits across geographically diverse publishers (peer-dominance failure mode).

---

## Run records

*(populated as experiments happen)*

### 2026-05-09 — Experiment A (variance baseline, NJ direct)

*Pending S15 execution. Plan: 5 broadcasts from Ben in Clifton NJ, no VPN. Both listeners (ben-laptop + hetzner-fra1). Expected: centroid clusters ~NY/NJ from ben-laptop; centroid clusters ~NY/NJ from hetzner-fra1 IF the geography signal is real and publisher-anchored.*

### 2026-05-XX — Experiment B (VPN distinguishability)

*Pending S16. Plan: same Ben in NJ, but routed through WireGuard tunnel to Hetzner Frankfurt. Expected: centroid shifts to Frankfurt area on both listeners. Centroid delta vs Experiment A should exceed 6000 km.*

### 2026-05-XX — Experiment C (capture/broadcast decoupling)

*Pending S17 (deferred). Plan: Ben signs in NJ, friend in Tel Aviv broadcasts. Expected: centroid Tel Aviv. Forces the threat-model caveat that geography reflects broadcast, not capture.*

### 2026-05-XX — Experiment D (public RPC failure mode)

*Pending. Plan: Ben broadcasts via Alchemy public Sepolia RPC instead of local geth. Expected: centroid AT Alchemy data center. Most important real-world finding for Phase 2 design constraints.*

---

## Decision log

*(append entries as Phase 1 progresses)*

- 2026-05-08 — Phase 1 kickoff. Geth Sepolia snap-sync started Friday evening.


## 2026-08-17 - Phase 1 result: NEGATIVE (project closed)

**Question:** Is a broadcaster's origin geography recoverable from the location of the first peer(s) that receive the media over the P2P gossip network - does origin location "pass down" to the first receiver?

**Answer: No.** The correlation is absent across all phase combinations tested. Evidence: Correlation_Plots_For_All_Phase_Combinations_v1.pdf (2026-04-22, 53MB, archived in the project Drive folder).

**Consequence:** First-hop gossip geography cannot serve as the location truth oracle this design depended on, so Phase 1 ends the thesis as attempted. The project is closed as a positive disproof - the experiment ran and answered its question.

**Post-closure artifacts (2026-08-16):** a location-commitment layer (salted-Merkle position commitments, bundle v0x02) and a sigma-protocol NIZK box-proof layer (zkloc) were built around the closure being surfaced. They notarize a location claim but cannot establish its truth; reusable only where a truth oracle already exists (hardware attestation, carrier signature, notary). Files pending commit from the workstation.

**Status:** Sepolia node decommissioned; no further work planned. This entry is authoritative over any doc that still describes Phase 1 as blocked or in progress.
