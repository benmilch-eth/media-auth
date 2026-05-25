"""api.py — FastAPI: GET /report/{tx_hash} composing all listener layers.

See docs/prototype-scope-v1.md §2 (Listener > api). Build step S12.

Composition order on /report/{tx_hash}:

    1. Look up the parsed CaptureBundle in db (written by main.py's watch loop
       when filter.parse_bundle succeeds on the calldata).
    2. Layer 1 — re-verify the ed25519 signature with verify.verify_capture_signature.
    3. Layer 2 — fetch block_number/block_timestamp from db (written by the
       watch loop when get_block_by_tx returns non-None).
    4. Layer 3 — fetch peer announcements from db, run through peers.first_hop_set
       to get the windowed deduplicated set, then peers.cluster_centroid for the
       centroid + spread, then peers.confidence_label.
    5. Self-loop detection per peers.detect_self_loop (using the listener's own
       enode, if known). Self-loop overrides the confidence label to "unknown".
    6. Caveat banners per docs/threat-model-phase1.md — always-on capture-vs-
       broadcast caveat, plus a self-loop caveat when applicable.
    7. Return a GeoReport with all of the above plus listener metadata so the
       verifier UI can show "as observed from <listener_id> @ <listener_geo>".

Architecture: factory pattern. create_app(context) returns a FastAPI instance
wired to the supplied ListenerContext. main.py calls this at startup; tests
call it with synthetic contexts (in-memory SqliteLedger, fake listener geo).
There is NO module-level `app` symbol — every caller is explicit about the
context.

The previous module-level-app stub from the original scaffold is removed
because it forced a load-time SqliteLedger creation, which broke testability
and made env-var ordering load-bearing.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel

from .db import SqliteLedger
from .geoip import GeoPoint
from .peers import (
    PeerAnnouncement,
    cluster_centroid,
    confidence_label,
    detect_self_loop,
    first_hop_set,
)
from .verify import verify_capture_signature


# --------------------------------------------------------------------------
# Pydantic response models
# --------------------------------------------------------------------------

# We wrap the listener.geoip.GeoPoint and listener.peers.PeerAnnouncement
# dataclasses in BaseModel mirrors for two reasons: (a) explicit JSON
# serialization shape we control and version, (b) ability to add
# coarsening/privacy transforms later (e.g., round lat/lon for verifier UI)
# without touching internal dataclasses.


class GeoPointModel(BaseModel):
    lat: float
    lon: float
    country: str
    city: Optional[str] = None

    @classmethod
    def from_dataclass(cls, gp: GeoPoint) -> "GeoPointModel":
        return cls(lat=gp.lat, lon=gp.lon, country=gp.country, city=gp.city)


class PeerAnnouncementModel(BaseModel):
    """Per-peer first-hop record for a tx. tx_hash omitted because the
    GeoReport context already pins it."""

    peer_enode: str
    peer_ip: str
    received_at_ns: int
    delta_ms: Optional[float] = None
    geo: Optional[GeoPointModel] = None

    @classmethod
    def from_dataclass(cls, a: PeerAnnouncement) -> "PeerAnnouncementModel":
        return cls(
            peer_enode=a.peer_enode,
            peer_ip=a.peer_ip,
            received_at_ns=a.received_at_ns,
            delta_ms=a.delta_ms,
            geo=GeoPointModel.from_dataclass(a.geo) if a.geo is not None else None,
        )


class GeoReport(BaseModel):
    """The full layered verification result for a tx hash."""

    tx_hash: str

    # Layer 1: capture-time signature math
    layer1_signature_valid: bool

    # Layer 2: chain timestamp (None until tx is mined)
    layer2_block_number: Optional[int] = None
    layer2_block_timestamp: Optional[int] = None

    # Layer 3: geographic cluster signal
    layer3_first_hop_count: int
    layer3_centroid: Optional[GeoPointModel] = None
    layer3_spread_km: Optional[float] = None
    layer3_confidence: Literal["high", "medium", "low", "unknown"]
    layer3_self_loop_detected: bool

    # Raw first-hop observations (for transparency / debugging)
    raw_announcements: list[PeerAnnouncementModel]

    # Listener metadata
    listener_id: str
    listener_geo: GeoPointModel

    # Caveat banners — non-optional integrity messaging per
    # docs/threat-model-phase1.md
    caveats: list[str]


# --------------------------------------------------------------------------
# Listener context (dependency injection target)
# --------------------------------------------------------------------------


@dataclass
class ListenerContext:
    """Everything /report/{tx_hash} needs to know about the running listener.
    Passed in at create_app() time so the same module is reusable across
    hardhat-mock and Sepolia-production deployments without env-var coupling
    inside api.py.
    """

    ledger: SqliteLedger
    listener_id: str
    listener_geo: GeoPoint
    listener_enode: Optional[str]
    window_ms: int = 500


# --------------------------------------------------------------------------
# Caveat strings — single source of truth, exported so tests can pin them
# --------------------------------------------------------------------------

CAVEAT_CAPTURE_VS_BROADCAST = (
    "Geography reflects broadcast time, not capture time. Capture-time geography "
    "requires Phase 2 device-bound signing inside a secure enclave."
)
CAVEAT_SELF_LOOP = (
    "Self-published content. Geography unverifiable when publisher and listener "
    "are the same node."
)


# --------------------------------------------------------------------------
# App factory
# --------------------------------------------------------------------------


def create_app(context: ListenerContext) -> FastAPI:
    """Construct a FastAPI app wired to the supplied ListenerContext.

    Used by main.py at startup with a real SqliteLedger and by tests with
    an in-memory SqliteLedger seeded with synthetic data.
    """
    app = FastAPI(
        title="media-auth Listener",
        version="0.1.0+phase1",
        description="Phase 1 listener service — pending-tx observation + per-tx geographic cluster math.",
    )
    app.state.context = context

    def get_context(request: Request) -> ListenerContext:
        return request.app.state.context

    @app.get("/health")
    async def health(ctx: ListenerContext = Depends(get_context)) -> dict:
        return {
            "status": "ok",
            "phase": "1",
            "version": "0.1.0",
            "listener_id": ctx.listener_id,
        }

    @app.get("/report/{tx_hash}", response_model=GeoReport)
    async def get_report(
        tx_hash: str,
        ctx: ListenerContext = Depends(get_context),
    ) -> GeoReport:
        # ---- input validation ----
        if not tx_hash.startswith("0x"):
            raise HTTPException(
                status_code=400,
                detail="tx_hash must be 0x-prefixed",
            )
        if len(tx_hash) != 66:
            raise HTTPException(
                status_code=400,
                detail="tx_hash must be 32-byte hex (66 chars including 0x)",
            )
        try:
            bytes.fromhex(tx_hash[2:])
        except ValueError:
            raise HTTPException(
                status_code=400,
                detail="tx_hash contains non-hex characters",
            )
        tx_hash_lc = tx_hash.lower()

        # ---- fetch persistence ----
        bundle = ctx.ledger.get_bundle(tx_hash_lc)
        announcements = ctx.ledger.for_tx(tx_hash_lc)
        block_ref = ctx.ledger.get_block_ref(tx_hash_lc)

        if bundle is None and not announcements:
            raise HTTPException(
                status_code=404,
                detail=f"tx {tx_hash_lc} not seen by this listener",
            )

        # ---- Layer 1: signature validity ----
        layer1_signature_valid = (
            verify_capture_signature(bundle) if bundle is not None else False
        )

        # ---- Layer 3: cluster math ----
        fh = first_hop_set(announcements, window_ms=ctx.window_ms)
        cluster = cluster_centroid(fh)
        self_loop = detect_self_loop(fh, ctx.listener_enode)

        if cluster is not None:
            label = confidence_label(
                cluster.first_hop_count, cluster.spread_km, self_loop
            )
            centroid_model: Optional[GeoPointModel] = GeoPointModel.from_dataclass(
                cluster.centroid
            )
            spread_km: Optional[float] = cluster.spread_km
            first_hop_count = cluster.first_hop_count
        else:
            label = confidence_label(0, None, self_loop)
            centroid_model = None
            spread_km = None
            first_hop_count = 0

        # ---- Caveats per threat-model-phase1.md ----
        caveats: list[str] = [CAVEAT_CAPTURE_VS_BROADCAST]
        if self_loop:
            caveats.append(CAVEAT_SELF_LOOP)

        # ---- Assemble response ----
        return GeoReport(
            tx_hash=tx_hash_lc,
            layer1_signature_valid=layer1_signature_valid,
            layer2_block_number=block_ref.number if block_ref is not None else None,
            layer2_block_timestamp=block_ref.timestamp_unix if block_ref is not None else None,
            layer3_first_hop_count=first_hop_count,
            layer3_centroid=centroid_model,
            layer3_spread_km=spread_km,
            layer3_confidence=label,
            layer3_self_loop_detected=self_loop,
            raw_announcements=[
                PeerAnnouncementModel.from_dataclass(a) for a in fh
            ],
            listener_id=ctx.listener_id,
            listener_geo=GeoPointModel.from_dataclass(ctx.listener_geo),
            caveats=caveats,
        )

    return app
