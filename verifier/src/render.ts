// render.ts — Layered verdict UI. Three colored badges + caveats.
// Implements docs/prototype-scope-v1.md §2 (Verifier > render).
// Build step S13 (~90 min, paired with main.ts and verify.ts).

interface GeoReport {
  tx_hash: string;
  layer1_signature_valid: boolean;
  layer2_block_number: number | null;
  layer2_block_timestamp: number | null;
  layer3_first_hop_count: number;
  layer3_centroid: { lat: number; lon: number; country: string; city: string | null } | null;
  layer3_spread_km: number | null;
  layer3_confidence: "high" | "medium" | "low" | "unknown";
  layer3_self_loop_detected: boolean;
  listener_id: string;
  listener_geo: { lat: number; lon: number; country: string; city: string | null };
}

// TODO S13:
//   - Render three layered cards (L1/L2/L3) with ✅/❌/❓ badges
//   - L1: signature_valid → ok/fail badge
//   - L2: block_timestamp → "Confirmed at <ISO timestamp>" / "pending" badge
//   - L3: confidence label → centroid map (text-only is fine for Phase 1)
//   - If self_loop_detected: yellow banner "Self-published — geography unverifiable"
//   - Always show: "Listener: <id> at <listener_geo.city>" so user knows the vantage

export function renderLayeredVerdict(report: GeoReport, container: HTMLElement): void {
  void report;
  void container;
  throw new Error("not implemented — S13");
}
