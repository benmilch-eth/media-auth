# Phase 1 Threat Model — What This Prototype Does NOT Prove

**Purpose:** keep the project honest. Phase 1 answers ONE question (is the geography signal real?). Anything else the prototype produces is uncalibrated and cannot be trusted as a security claim.

**Companion to:** `prototype-scope-v1.md` §0, §8.

---

## What Phase 1 IS measuring

- **L1 (Capture signature validity):** "Some device holding key K signed this hash." Phase 1 confirms ed25519 signature math is correct. Nothing more.
- **L2 (Chain timestamp):** "This hash existed at block timestamp T." Phase 1 confirms tx is mined and block timestamp is recorded.
- **L3 (Probabilistic geography):** "First-hop gossip peers cluster near (lat, lon)." Phase 1 measures whether this cluster correlates with publisher location across many runs.

**The whole point of Phase 1: does L3 work? Not "is the system secure" — only "does the geography measurement carry signal."**

---

## What Phase 1 explicitly does NOT prove

### 1. Capture authenticity in any meaningful sense
A web-app file upload proves nothing about whether a phone's camera produced the bytes. Phase 1's signature only proves "someone holding this device key signed this hash." A user can sign a photo of a screen showing a deepfake. They can sign a JPEG of a kitten. The protocol can't tell.

**Phase 2 fix:** mobile + secure enclave + hardware attestation.

### 2. Geography of capture
Phase 1 measures geography of **broadcast**. Capture and broadcast can be decoupled (see Experiment C). A signed bundle can be created in Tehran, sent to a friend in NJ via Signal, and broadcast from NJ — Phase 1 will report NJ.

**Phase 2 fix:** bind capture and broadcast by signing inside a tamper-resistant enclave at capture time, with broadcast required within a tight time window.

### 3. Resistance to state-level adversaries
A nation-state running 50 Sepolia nodes inside Tehran can manufacture a "first-hop cluster in Tehran" for any tx. Phase 1 doesn't try to defeat this.

**Phase 2+ research direction:** stake-weighted peer trust, attestation networks, witness diversity.

### 4. Deepfake detection
A deepfake video, played on a screen, filmed by a real phone, signed correctly, broadcast correctly, will pass every layer.

**Phase 6 (research):** sensor pattern noise analysis, screen-detection ML, hardware-attested liveness.

### 5. Identity binding
Device key ≠ person. Phase 1 deliberately avoids requiring identity proofs. A user's device key proves the device, not the human.

**This is a deliberate design choice, not a gap.** Identity binding via separate proofs is opt-in for users who want it.

### 6. Single-listener trust
The listener API is currently the verifier's source of truth. The listener becomes a single point of trust the project explicitly opposes. **Phase 1 acceptable scope:** listener is private to Ben + the verifier UI hits Ben's listener.

**Phase 5 (decentralization):** multiple parties run listeners, verifiers cross-reference, no single point of trust.

### 7. Production-RPC users
If a user broadcasts via Alchemy/Infura/Ankr public RPC, the geography signal degrades to the RPC provider's data center. Phase 1 confirms this via Experiment D. Phase 1 does NOT solve the consumer-product version of "how does a phone participate in mempool gossip."

**Phase 2 design constraints:** node-light-client embedded in mobile app, OR friendly relay network, OR accept that "user runs their own node" is the geography precondition.

---

## What we'll surface in the verifier UI (per Experiment C finding)

A yellow caveat banner:

> **"Geography reflects broadcast time, not capture time. Capture-time geography requires Phase 2 device-bound signing inside a secure enclave."**

And the self-loop banner (per Experiment B):

> **"Self-published content. Geography unverifiable when publisher and listener are the same node."**

These are not optional — they're the integrity of the project.
