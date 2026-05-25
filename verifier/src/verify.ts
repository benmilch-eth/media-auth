// verify.ts — Client-side re-verification of layer 1 sig.
// Doesn't trust the listener's claim; re-runs the ed25519 check locally.
// Implements docs/prototype-scope-v1.md §2 (Verifier > verify).

// TODO S13:
//   - import { sha256 } from "../../client/src/crypto.js" (relative path or symlink)
//   - import * as ed from "@noble/ed25519"
//   - export async function verifySignature(hashHex, pubkeyHex, sigHex): Promise<boolean>
//     - Parse hex strings to Uint8Array
//     - Call ed.verifyAsync(sig, hash, pubkey)
//     - Return result; never throw on bad input — return false

export async function verifySignatureLocally(
  hashHex: string,
  pubkeyHex: string,
  sigHex: string
): Promise<boolean> {
  void hashHex;
  void pubkeyHex;
  void sigHex;
  throw new Error("not implemented — S13");
}
