// main.ts — Bootstrap, wires DOM events to capture/broadcast
// Implements docs/prototype-scope-v1.md §2 (Client main signatures).
// Build step S6 — completed 2026-05-18.

import { generateOrLoadDeviceKey, type DeviceKeypair } from "./crypto.js";
import { captureFromFile, type CaptureBundle } from "./capture.js";
import { encodeBundleAsCalldata, decodeBundleFromCalldata } from "./encoding.js";
import { broadcastBundle } from "./chain.js";
import { getOrCreateBurnerWallet } from "./storage.js";

// Phase 1 mock target: Hardhat on port 8547 (8545/8546 are reserved for the
// eventual geth-sepolia node). For real Sepolia, point at http://127.0.0.1:8545
// once geth + a consensus client are both running.
const RPC_URL = "http://127.0.0.1:8547";

// Module-scope state — populated on load + by user interaction.
let deviceKey: DeviceKeypair | null = null;
let burner: { privKeyHex: string; address: `0x${string}` } | null = null;
let selectedFile: File | null = null;
let pendingBundle: CaptureBundle | null = null;

async function init() {
  deviceKey = await generateOrLoadDeviceKey();
  burner = getOrCreateBurnerWallet();
  document.getElementById("pubkey")!.textContent = bytesToHex(deviceKey.publicKey);
  document.getElementById("burner-addr")!.textContent = burner.address;

  const fileInput = document.getElementById("file-input") as HTMLInputElement;
  const captureBtn = document.getElementById("capture-btn") as HTMLButtonElement;
  const broadcastBtn = document.getElementById("broadcast-btn") as HTMLButtonElement;
  const contentHashEl = document.getElementById("content-hash")!;
  const txHashEl = document.getElementById("tx-hash")!;

  fileInput.addEventListener("change", () => {
    selectedFile = fileInput.files?.[0] ?? null;
    pendingBundle = null;
    contentHashEl.textContent = "—";
    txHashEl.textContent = "—";
    broadcastBtn.disabled = true;
    captureBtn.disabled = selectedFile === null;
    if (selectedFile) {
      log(`Selected: ${selectedFile.name} (${selectedFile.size.toLocaleString()} bytes)`);
    }
  });

  captureBtn.addEventListener("click", async () => {
    if (!selectedFile || !deviceKey) return;
    captureBtn.disabled = true;
    log(`Hashing + signing ${selectedFile.name}…`);
    try {
      const bundle = await captureFromFile(selectedFile, deviceKey);
      pendingBundle = bundle;
      const calldata = encodeBundleAsCalldata(bundle);

      // Round-trip sanity check
      const decoded = decodeBundleFromCalldata(calldata);
      const roundTripOk =
        decoded !== null &&
        decoded.contentHash !== undefined &&
        decoded.publicKey !== undefined &&
        decoded.signature !== undefined &&
        bytesEqual(decoded.contentHash, bundle.contentHash) &&
        bytesEqual(decoded.publicKey, bundle.publicKey) &&
        bytesEqual(decoded.signature, bundle.signature);

      contentHashEl.textContent = "0x" + bytesToHex(bundle.contentHash);
      broadcastBtn.disabled = false;

      log(
        `Capture complete.
  file:             ${bundle.fileName} (${bundle.fileSize.toLocaleString()} bytes)
  content_hash:     0x${bytesToHex(bundle.contentHash)}
  public_key:       0x${bytesToHex(bundle.publicKey)}
  signature:        0x${bytesToHex(bundle.signature)}
  calldata_length:  ${(calldata.length - 2) / 2} bytes  (expected 133)
  round_trip_ok:    ${roundTripOk ? "yes ✓" : "NO ✗ — encoding bug!"}

Now click "Broadcast to Sepolia" to send this bundle to the Hardhat mock and watch your listener detect it.`,
      );
    } catch (err) {
      log(`Capture error: ${err instanceof Error ? err.message : String(err)}`);
      captureBtn.disabled = false;
    }
  });

  broadcastBtn.addEventListener("click", async () => {
    if (!pendingBundle || !burner) return;
    broadcastBtn.disabled = true;
    log(`Broadcasting to ${RPC_URL}…`);
    try {
      const result = await broadcastBundle(pendingBundle, burner.privKeyHex, RPC_URL);
      txHashEl.textContent = result.txHash;
      log(
        `Broadcast complete.
  rpc_url:         ${result.rpcUrl}
  tx_hash:         ${result.txHash}
  submitted_at:    ${new Date(result.submittedAtClient).toISOString()}

CHECK YOUR LISTENER WINDOW. You should see "media-auth tx #N" with the same
content_hash as above, and "L1 signature_valid: True".

This is the moment your real client and your real listener handshake for the
first time — same crypto, same encoding, same network plumbing.`,
      );
    } catch (err) {
      log(`Broadcast error: ${err instanceof Error ? err.message : String(err)}`);
      broadcastBtn.disabled = false;
    }
  });

  log(
    `Initialized.
  Device pubkey:  ${bytesToHex(deviceKey.publicKey)}
  Burner address: ${burner.address}
  RPC target:     ${RPC_URL}  (Hardhat mock; chain id 31337)

Pick a file to test the full pipeline: hash → sign → encode → broadcast → listener.`,
  );
}

function bytesToHex(bytes: Uint8Array): string {
  return Array.from(bytes).map(b => b.toString(16).padStart(2, "0")).join("");
}

function bytesEqual(a: Uint8Array, b: Uint8Array): boolean {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) {
    if (a[i] !== b[i]) return false;
  }
  return true;
}

function log(msg: string): void {
  const el = document.getElementById("log");
  if (el) el.textContent = msg;
}

init().catch(err => {
  console.error(err);
  log(`Init error: ${err instanceof Error ? err.message : String(err)}`);
});
