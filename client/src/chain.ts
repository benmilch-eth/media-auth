// chain.ts — Sepolia/Hardhat tx construction + raw broadcast via local node
// Implements docs/prototype-scope-v1.md §2 (Client chain signatures).
// Build step S6 — completed 2026-05-18.
//
// CRITICAL: in production this must broadcast through a LOCAL geth-sepolia
// node, NOT Alchemy/Infura/Ankr. Public RPC erases the geography signal — see
// prototype-scope-v1.md §0.2 for why. For Phase 1 mock testing we point at
// the local Hardhat node (port 8547) which exhibits the same RPC surface.

import { createWalletClient, http, parseEther, type Hex } from "viem";
import { privateKeyToAccount } from "viem/accounts";
import { hardhat, sepolia } from "viem/chains";

import type { CaptureBundle } from "./capture.js";
import { encodeBundleAsCalldata } from "./encoding.js";

// Hardhat's deterministic account #0 — well-known dev private key, 10000 ETH.
// Used ONLY when the target RPC is the local Hardhat mock (chain id 31337) and
// the user's burner has zero balance. Safe because this key only has funds on
// local dev networks; sending real ETH to its address loses the money instantly.
const HARDHAT_ACCOUNT_0_PRIV =
  "0xac0974bec39a17e36ba4a6b4d238ff944bacb478cbed5efcae784d7bf4f2ff80";
const HARDHAT_CHAIN_ID = 31337;

export interface BroadcastResult {
  txHash: `0x${string}`;
  rpcUrl: string;
  submittedAtClient: number;
}

/**
 * Build an EIP-1559 self-transfer (value=0, to=self) carrying the encoded
 * 133-byte bundle as calldata, sign it with the burner secp256k1 key, and
 * submit via `eth_sendRawTransaction` against `rpcUrl`.
 *
 * Why a self-transfer: we need a tx whose calldata is the bundle. The
 * cheapest, simplest tx that carries arbitrary calldata is a 0-value transfer
 * to yourself. No smart contract required.
 *
 * Chain selection: we infer chain by probing the RPC's reported chain id and
 * matching to a known viem-chains definition. This means the same code path
 * works against the Hardhat mock (chainId 31337) and real Sepolia (11155111)
 * without a config switch. Unknown chain ids fall back to a permissive
 * configuration — viem will still send the tx; the chain object is mostly
 * used for gas-estimation defaults.
 */
export async function broadcastBundle(
  bundle: CaptureBundle,
  burnerKeyHex: string,
  rpcUrl: string,
): Promise<BroadcastResult> {
  const account = privateKeyToAccount(burnerKeyHex as Hex);

  // Probe the chain id once so we can pick the right viem-chains object.
  // viem's `createWalletClient` needs `chain` for nonce + gas-price defaults.
  const chainId = await probeChainId(rpcUrl);
  const chain = chainId === HARDHAT_CHAIN_ID ? hardhat : chainId === 11155111 ? sepolia : undefined;

  // Dev convenience: if we're on Hardhat and the burner has no ETH, fund it
  // from account #0. On real Sepolia, the burner must already have testnet
  // ETH from a faucet — we surface that as a clear error rather than silently
  // attempting to fund.
  if (chainId === HARDHAT_CHAIN_ID) {
    await ensureFundedOnHardhat(rpcUrl, account.address);
  }

  const walletClient = createWalletClient({
    account,
    chain,
    transport: http(rpcUrl),
  });

  const calldata = encodeBundleAsCalldata(bundle);

  const submittedAtClient = Date.now();
  const txHash = await walletClient.sendTransaction({
    to: account.address, // self-transfer; only the calldata matters
    value: 0n,
    data: calldata,
  });

  return { txHash, rpcUrl, submittedAtClient };
}

/**
 * Quick eth_chainId probe to a JSON-RPC endpoint. Returns the chain id as a
 * number, or `null` if the RPC didn't respond as expected. Used by
 * broadcastBundle to pick the right viem chain object.
 */
async function probeChainId(rpcUrl: string): Promise<number | null> {
  try {
    const response = await fetch(rpcUrl, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        method: "eth_chainId",
        params: [],
        id: 1,
      }),
    });
    const data = (await response.json()) as { result?: string };
    if (typeof data.result === "string") {
      return parseInt(data.result, 16);
    }
    return null;
  } catch {
    return null;
  }
}

/**
 * Check the target address's ETH balance; if zero, send 1 ETH from Hardhat's
 * well-known account #0. No-op if the address already has any balance. Only
 * safe on a Hardhat dev node — calling this against any real network would
 * fail because account #0's well-known private key has no funds on mainnet or
 * testnets.
 */
async function ensureFundedOnHardhat(
  rpcUrl: string,
  address: `0x${string}`,
): Promise<void> {
  // Probe balance via raw JSON-RPC to avoid spinning up a second viem client
  // just for one balance check.
  const response = await fetch(rpcUrl, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      jsonrpc: "2.0",
      method: "eth_getBalance",
      params: [address, "latest"],
      id: 2,
    }),
  });
  const data = (await response.json()) as { result?: string };
  const balanceHex = typeof data.result === "string" ? data.result : "0x0";
  const balance = BigInt(balanceHex);
  if (balance > 0n) return;

  // Fund 1 ETH from Hardhat account #0.
  const funder = privateKeyToAccount(HARDHAT_ACCOUNT_0_PRIV as Hex);
  const funderWallet = createWalletClient({
    account: funder,
    chain: hardhat,
    transport: http(rpcUrl),
  });
  await funderWallet.sendTransaction({
    to: address,
    value: parseEther("1"),
  });
}
