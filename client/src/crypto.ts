// crypto.ts — ed25519 device key + SHA-256 + signing
// Implements docs/prototype-scope-v1.md §2 (Client crypto signatures).
// Build step S4 (~90 min) — completed 2026-05-18.

import * as ed from "@noble/ed25519";

export interface DeviceKeypair {
  publicKey: Uint8Array;   // 32 bytes
  secretKey: Uint8Array;   // 64 bytes — concat(privateKey32 || publicKey32)
}

const STORAGE_KEY = "media-auth-device-key-v1";

/**
 * Returns the device's ed25519 keypair, generating + persisting a fresh one
 * if none exists. **First use is irreversible** — once generated, this key IS
 * the device identity. Losing localStorage means losing all attributable
 * captures from this device.
 *
 * Async because we use `@noble/ed25519` v2's async `getPublicKeyAsync` API,
 * which avoids needing to wire in a SHA-512 hash provider (the sync path
 * requires `ed.hashes.sha512 = ...` from `@noble/hashes/sha512`). For a
 * browser-only Phase 1 prototype, the async path is simpler.
 *
 * Storage format: JSON `{ publicKey: number[], secretKey: number[] }` where
 * each array is the byte values of the corresponding Uint8Array. JSON is the
 * cheapest browser-safe serialization; we explicitly do NOT use base64 to
 * avoid the encode/decode dance and the risk of off-by-one in padding logic.
 */
export async function generateOrLoadDeviceKey(): Promise<DeviceKeypair> {
  const stored = localStorage.getItem(STORAGE_KEY);
  if (stored !== null) {
    try {
      const parsed = JSON.parse(stored) as {
        publicKey: number[];
        secretKey: number[];
      };
      if (
        Array.isArray(parsed.publicKey) &&
        parsed.publicKey.length === 32 &&
        Array.isArray(parsed.secretKey) &&
        parsed.secretKey.length === 64
      ) {
        return {
          publicKey: new Uint8Array(parsed.publicKey),
          secretKey: new Uint8Array(parsed.secretKey),
        };
      }
      // Fall through: corrupted shape — regenerate. Warn so we know.
      console.warn(
        "media-auth: stored device key has wrong shape; regenerating",
      );
    } catch {
      console.warn(
        "media-auth: stored device key failed to parse as JSON; regenerating",
      );
    }
  }

  // Generate fresh keypair. ed.utils.randomPrivateKey() uses
  // crypto.getRandomValues internally — secure RNG in browser.
  const privateKey = ed.utils.randomPrivateKey();           // 32 bytes
  const publicKey = await ed.getPublicKeyAsync(privateKey); // 32 bytes

  // Build the 64-byte "expanded" secretKey as concat(priv || pub). This
  // matches the convention used by NaCl and several Cosmos / Solana SDKs:
  // bytes 0..31 = the 32-byte ed25519 seed; bytes 32..63 = the derived
  // public key. signAsync only needs the first 32 bytes (the seed), but
  // keeping both together in one field means we don't have to track them
  // separately in calling code.
  const secretKey = new Uint8Array(64);
  secretKey.set(privateKey, 0);
  secretKey.set(publicKey, 32);

  const pair: DeviceKeypair = { publicKey, secretKey };

  localStorage.setItem(
    STORAGE_KEY,
    JSON.stringify({
      publicKey: Array.from(publicKey),
      secretKey: Array.from(secretKey),
    }),
  );

  return pair;
}

/**
 * SubtleCrypto SHA-256. For Phase 1 we keep it single-shot — any input that
 * fits in memory is hashed in one call. The TODO note about streaming for
 * files >50MB is documented as Phase 1.5 work; the calling code in
 * `capture.ts` will chunk large files at the file-read layer if needed.
 */
export async function sha256(bytes: Uint8Array): Promise<Uint8Array> {
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return new Uint8Array(digest);
}

/**
 * 64-byte ed25519 signature over a 32-byte content hash. Uses the first 32
 * bytes of secretKey (the ed25519 seed); the trailing 32 bytes (the
 * publicKey copy) are unused here but kept in DeviceKeypair for convenience.
 *
 * @noble/ed25519 v2 splits sync and async APIs. We use `signAsync` because
 * it leverages SubtleCrypto under the hood and doesn't require a separately-
 * imported SHA-512 implementation. Identical security properties to the
 * sync path; just one less dependency.
 */
export async function signContent(
  hash: Uint8Array,
  key: DeviceKeypair,
): Promise<Uint8Array> {
  if (hash.length !== 32) {
    throw new Error(`signContent: hash must be 32 bytes, got ${hash.length}`);
  }
  if (key.secretKey.length !== 64) {
    throw new Error(
      `signContent: secretKey must be 64 bytes, got ${key.secretKey.length}`,
    );
  }
  return ed.signAsync(hash, key.secretKey.slice(0, 32));
}
