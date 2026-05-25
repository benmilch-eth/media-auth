// broadcast-fake.mjs — submit a media-auth tx with a DELIBERATELY INVALID
// signature, so listen.py demonstrates "magic detected, bundle parsed,
// signature_valid: false". This exercises the magic + parse path in filter.py
// without involving real ed25519 crypto.
//
// For the signed-and-valid path, see broadcast-signed.mjs.
//
// Usage: `node broadcast-fake.mjs` (after `npx hardhat node` is running)

import { createWalletClient, http } from "viem";
import { privateKeyToAccount } from "viem/accounts";
import { hardhat } from "viem/chains";

// Hardhat default account #0 — funded with 10000 ETH; well-known dev key.
// Safe because it only exists on a local hardhat node.
const HARDHAT_ACCOUNT_0_PRIV =
  "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80";

const MAGIC_HEX = "4d454441"; // "MEDA"
const VERSION_HEX = "01";

// 32 bytes content hash + 32 bytes pubkey + 64 bytes signature, all fake.
const fakeHash = "11".repeat(32);
const fakePubkey = "22".repeat(32);
const fakeSig = "33".repeat(64);

const calldata = `0x${MAGIC_HEX}${VERSION_HEX}${fakeHash}${fakePubkey}${fakeSig}`;

const account = privateKeyToAccount(HARDHAT_ACCOUNT_0_PRIV);
const client = createWalletClient({
  account,
  chain: hardhat,
  transport: http("http://127.0.0.1:8547"),  // 8545 reserved for geth-sepolia
});

const txHash = await client.sendTransaction({
  to: account.address, // self-transfer; we only care about the calldata
  value: 0n,
  data: calldata,
});

console.log("Broadcast fake media-auth tx");
console.log("  tx_hash:        ", txHash);
console.log("  calldata bytes: ", (calldata.length - 2) / 2);
console.log("  signature_valid expected: false (sig is 0x33...)");
