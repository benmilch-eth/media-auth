// main.ts — Verifier bootstrap; wires tx-hash input → fetch listener → render.
// Implements docs/prototype-scope-v1.md §2 (Verifier > main).
// Build step S13 (~90 min).

// TODO S13:
//   - Wire #verify-btn click handler
//   - Fetch GET /report/{tx_hash} from listener (default http://localhost:8765)
//   - Re-verify L1 sig client-side (don't trust listener) using shared crypto.ts
//   - Call render.ts to draw the layered verdict UI

const LISTENER_URL = "http://localhost:8765";

async function init() {
  const btn = document.getElementById("verify-btn") as HTMLButtonElement | null;
  const input = document.getElementById("tx-input") as HTMLInputElement | null;
  const report = document.getElementById("report");
  if (!btn || !input || !report) return;

  btn.addEventListener("click", async () => {
    const txHash = input.value.trim();
    if (!txHash.startsWith("0x") || txHash.length !== 66) {
      report.innerHTML = '<div style="color: #900">Invalid tx hash (must be 0x + 64 hex)</div>';
      return;
    }
    report.innerHTML = "<div>Fetching report…</div>";
    try {
      const res = await fetch(`${LISTENER_URL}/report/${txHash}`);
      if (!res.ok) {
        report.innerHTML = `<div style="color: #900">Listener returned ${res.status}: ${await res.text()}</div>`;
        return;
      }
      const data = await res.json();
      // TODO S13: pass data to render.ts → renderLayeredVerdict(data, report)
      report.innerHTML = `<pre>${JSON.stringify(data, null, 2)}</pre>`;
    } catch (err) {
      report.innerHTML = `<div style="color: #900">Network error: ${(err as Error).message}</div>`;
    }
  });
}

init();
