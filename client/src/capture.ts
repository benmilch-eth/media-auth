// capture.ts — File -> hash -> sign -> CaptureBundle
// Implements docs/prototype-scope-v1.md §2 (Client capture signatures).
// Build step S5 — completed 2026-05-18.

import { sha256, signContent, type DeviceKeypair } from "./crypto.js";

export interface CaptureBundle {
  contentHash: Uint8Array;   // 32
  publicKey: Uint8Array;     // 32
  signature: Uint8Array;     // 64
  fileName: string;
  fileSize: number;
  capturedAtClient: number;  // unix ms, untrusted client clock
}

/**
 * Read a File from disk, hash the bytes (SHA-256), sign the hash with the
 * device's ed25519 key, and return a CaptureBundle suitable for encoding +
 * broadcast. Does NOT upload the file in Phase 1 — only the bundle (133 bytes)
 * goes on-chain. The file stays on the user's machine.
 *
 * Phase 1 implementation: single-shot read via `file.arrayBuffer()`. This is
 * fine for files up to a few hundred MB on modern browsers — SubtleCrypto's
 * SHA-256 internally streams in chunks even when given a flat buffer. The
 * scoping doc flagged streaming-via-ReadableStream as a Phase 1.5 optimization
 * for files >50MB; deferring per that guidance until a real user hits the
 * memory ceiling.
 *
 * The `capturedAtClient` timestamp is **untrusted** — the user's clock can be
 * anything. It exists so the verifier UI can show "client says X, chain says Y"
 * and surface the delta. Layer 2 (chain block timestamp) is the trustworthy
 * timestamp; this field is informational only.
 */
export async function captureFromFile(
  file: File,
  key: DeviceKeypair,
): Promise<CaptureBundle> {
  const arrayBuffer = await file.arrayBuffer();
  const fileBytes = new Uint8Array(arrayBuffer);

  const contentHash = await sha256(fileBytes);
  const signature = await signContent(contentHash, key);

  return {
    contentHash,
    publicKey: key.publicKey,
    signature,
    fileName: file.name,
    fileSize: file.size,
    capturedAtClient: Date.now(),
  };
}
