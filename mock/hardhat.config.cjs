// hardhat.config.cjs — minimal config for the mock listener harness.
//
// We don't deploy any contracts; we only use hardhat as a local JSON-RPC node
// that supports eth_subscribe('newPendingTransactions') over WebSocket.
//
// Hardhat exposes both HTTP and WS on the same port (default 8545).

/** @type import('hardhat/config').HardhatUserConfig */
module.exports = {
  solidity: "0.8.24", // unused but hardhat insists on a compiler version
  networks: {
    hardhat: {
      chainId: 31337,
      mining: {
        // Auto-mining: txs are mined into a block ~immediately after submission.
        // Mempool dwell time is near-zero, but subscriptions still fire — that
        // exercises the listener plumbing. Real propagation latency comes from
        // Sepolia, not from this mock.
        auto: true,
        interval: 0,
      },
      // Default 10000 ETH on each of the 20 test accounts.
    },
  },
};
