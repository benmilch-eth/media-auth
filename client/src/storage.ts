// storage.ts — localStorage wrapper for device key + burner wallet
// Implements docs/prototype-scope-v1.md §2 (Client storage signatures).
// Build step S6 piece — pulled forward to S4 2026-05-18 so main.ts compiles
// and we can verify the full keygen flow in the browser.

import { privateKeyToAccount, generatePrivateKey } from "viem/accounts";

const BURNER_KEY = "media-auth-burner-wallet-v1";

/**
 * Generates and stores a secp256k1 burner key in localStorage on first use.
 *
 * **WARNING:** localStorage is not secure storage. Acceptable for Sepolia
 * testnet ETH only — never put mainnet ETH or any real value behind this
 * wallet. Phase 2 must use a proper secret store (mobile keychain, etc.).
 *
 * The stored format is the raw hex private key (`0x` + 64 hex chars). The
 * address is derived deterministically each load, so we don't need to store
 * it separately.
 */
export function getOrCreateBurnerWallet(): {
  privKeyHex: string;
  address: `0x${string}`;
} {
  const stored = localStorage.getItem(BURNER_KEY);
  if (
    stored !== null &&
    stored.startsWith("0x") &&
    stored.length === 66 // 0x + 64 hex chars = 66
  ) {
    const privKeyHex = stored as `0x${string}`;
    const account = privateKeyToAccount(privKeyHex);
    return { privKeyHex, address: account.address };
  }
  // Generate fresh.
  const privKeyHex = generatePrivateKey();
  const account = privateKeyToAccount(privKeyHex);
  localStorage.setItem(BURNER_KEY, privKeyHex);
  return { privKeyHex, address: account.address };
}
