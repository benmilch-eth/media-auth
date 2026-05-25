// broadcast-signed.mjs — submit a media-auth tx with a REAL ed25519 signature
// over a real SHA-256 content hash. listen.py should report
// "signature_valid: true" for this one.
//
// This is the closest thing to what client/src/capture.ts will do in a
// browser, just running in Node and submitting to hardhat instead of Sepolia.
//
// Usage: `node broadcast-signed.mjs` (after `npx hardhat node` is running)

import { createWalletClient, http } from "viem";
import { privateKeyToAccount } from "viem/accounts";
import { hardhat } from "viem/chains";
import * as ed from "@noble/ed25519";
import { sha256 } from "@noble/hashes/sha256";

// Hardhat default account #0 — well-known dev key, only valid on local node.
const HARDHAT_ACCOUNT_0_PRIV =
  "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80";

const MAGIC_HEX = "4d454441";
const VERSION_HEX = "01";

const toHex = (bytes) =>
  Array.from(bytes)
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");

// Generate a fresh ed25519 device key (in production this lives in
// localStorage on the user's phone).
const devicePriv = ed.utils.randomPrivateKey();
const devicePub = await ed.getPublicKeyAsync(devicePriv);

// Fake content + real SHA-256 hash + real ed25519 sign.
const fakeContent = new TextEncoder().encode(
  `hardhat-mock-content-${Date.now()}-${Math.random()}`,
);
const contentHash = sha256(fakeContent);
const signature = await ed.signAsync(contentHash, devicePriv);

const calldata = `0x${MAGIC_HEX}${VERSION_HEX}${toHex(contentHash)}${toHex(devicePub)}${toHex(signature)}`;

const account = privateKeyToAccount(HARDHAT_ACCOUNT_0_PRIV);
const client = createWalletClient({
  account,
  chain: hardhat,
  transport: http("http://127.0.0.1:8547"),  // 8545 reserved for geth-sepolia
});

const txHash = await client.sendTransaction({
  to: account.address,
  value: 0n,
  data: calldata,
});

console.log("Broadcast signed media-auth tx");
console.log("  tx_hash:        ", txHash);
console.log("  device_pubkey:  ", "0x" + toHex(devicePub));
console.log("  content_hash:   ", "0x" + toHex(contentHash));
console.log("  signature_valid expected: true");
