"""media-auth Phase 1 listener service.

Observes Sepolia mempool via local geth-sepolia IPC, builds a per-tx peer
announcement ledger, and computes geographic centroids from peer IPs.

See ../docs/prototype-scope-v1.md §2 (Listener function signatures) and §4
(build steps S7-S12).
"""

__version__ = "0.1.0-phase1"
