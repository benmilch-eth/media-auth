// encoding.ts — bundle <-> calldata layout
// Implements docs/prototype-scope-v1.md §2 (Client encoding signatures).
// Build step S5 — completed 2026-05-18.
//
// Layout (133 bytes total):
//   bytes  0..3   magic = "MEDA" (0x4D 0x45 0x44 0x41)
//   byte   4      version = 0x01
//   bytes  5..36  contentHash (SHA-256, 32 bytes)
//   bytes 37..68  publicKey (ed25519, 32 bytes)
//   bytes 69..132 signature (ed25519, 64 bytes)
//
// Returned as 0x-prefixed lowercase hex (267-char string for the full bundle).
// The listener's filter.parse_bundle uses the matching layout in Python; if
// either side changes, BOTH must change together. The encoding is intentionally
// fixed-width with no length prefixes to keep the parser trivial.

import type { CaptureBundle } from "./capture.js";

export const MAGIC = new Uint8Array([0x4D, 0x45, 0x44, 0x41]); // "MEDA"
export const VERSION = 0x01;
export const BUNDLE_BYTE_LEN = 133;

// Byte offsets — pulled out as constants so the layout is grep-able and the
// encode/decode functions can't drift from each other.
const OFFSET_MAGIC = 0;
const OFFSET_VERSION = 4;
const OFFSET_HASH = 5;
const OFFSET_PUBKEY = 37;
const OFFSET_SIG = 69;

function bytesToHex(bytes: Uint8Array): string {
  // Manual hex conversion — avoids the @noble/hashes dep just for utils.
  const HEX = "0123456789abcdef";
  let out = "";
  for (let i = 0; i < bytes.length; i++) {
    const b = bytes[i];
    out += HEX[(b >> 4) & 0xf] + HEX[b & 0xf];
  }
  return out;
}

function hexToBytes(hex: string): Uint8Array | null {
  if (hex.length % 2 !== 0) return null;
  const bytes = new Uint8Array(hex.length / 2);
  for (let i = 0; i < bytes.length; i++) {
    const hi = parseInt(hex[i * 2], 16);
    const lo = parseInt(hex[i * 2 + 1], 16);
    if (Number.isNaN(hi) || Number.isNaN(lo)) return null;
    bytes[i] = (hi << 4) | lo;
  }
  return bytes;
}

/**
 * Pack a CaptureBundle into the wire format described at top of file.
 * Throws on field-size mismatch — encoding is fixed-width.
 */
export function encodeBundleAsCalldata(bundle: CaptureBundle): `0x${string}` {
  if (bundle.contentHash.length !== 32) {
    throw new Error(
      `encodeBundleAsCalldata: contentHash must be 32 bytes, got ${bundle.contentHash.length}`,
    );
  }
  if (bundle.publicKey.length !== 32) {
    throw new Error(
      `encodeBundleAsCalldata: publicKey must be 32 bytes, got ${bundle.publicKey.length}`,
    );
  }
  if (bundle.signature.length !== 64) {
    throw new Error(
      `encodeBundleAsCalldata: signature must be 64 bytes, got ${bundle.signature.length}`,
    );
  }

  const out = new Uint8Array(BUNDLE_BYTE_LEN);
  out.set(MAGIC, OFFSET_MAGIC);
  out[OFFSET_VERSION] = VERSION;
  out.set(bundle.contentHash, OFFSET_HASH);
  out.set(bundle.publicKey, OFFSET_PUBKEY);
  out.set(bundle.signature, OFFSET_SIG);

  return `0x${bytesToHex(out)}` as `0x${string}`;
}

/**
 * Inverse of `encodeBundleAsCalldata`. Returns the three bundle fields parsed
 * from calldata, or `null` if the input doesn't look like a media-auth bundle:
 *
 *   - Wrong magic prefix → null (this is the cheap reject path for non-MEDA txs)
 *   - Unknown version → null
 *   - Too short → null
 *   - Trailing bytes → tolerated (forward compatibility — Phase 2 may add
 *     fields after the signature, and Phase 1 readers should ignore them)
 *
 * Returns Partial<CaptureBundle> because the calldata doesn't carry the
 * file metadata fields (fileName, fileSize, capturedAtClient) — those live
 * client-side only and are not on-chain.
 */
export function decodeBundleFromCalldata(
  hex: string,
): Partial<CaptureBundle> | null {
  let h = hex;
  if (h.startsWith("0x") || h.startsWith("0X")) h = h.slice(2);
  const bytes = hexToBytes(h);
  if (bytes === null) return null;
  if (bytes.length < BUNDLE_BYTE_LEN) return null;

  // Magic check — fast reject path for non-MEDA txs.
  for (let i = 0; i < MAGIC.length; i++) {
    if (bytes[OFFSET_MAGIC + i] !== MAGIC[i]) return null;
  }

  // Version check — unknown versions are rejected; Phase 2 will add 0x02 etc.
  if (bytes[OFFSET_VERSION] !== VERSION) return null;

  return {
    contentHash: bytes.slice(OFFSET_HASH, OFFSET_HASH + 32),
    publicKey: bytes.slice(OFFSET_PUBKEY, OFFSET_PUBKEY + 32),
    signature: bytes.slice(OFFSET_SIG, OFFSET_SIG + 64),
  };
}
