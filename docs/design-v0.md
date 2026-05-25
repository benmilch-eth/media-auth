# Media Authenticity Project — Design v0

**Author:** Ben Milch
**Date:** 2026-05-07
**Status:** SUPERSEDED 2026-05-08 by [prototype-scope-v1.md](./prototype-scope-v1.md). Three load-bearing errors caught in v0 (sequencer-based L2 chain choice was wrong instrument; web-app-via-RPC erases the geography signal; single listener measures the listener bias not the publisher). v0 retained for design-trail context only — DO NOT BUILD against this doc. v1 is the buildable spec.
**Working name:** TBD ("Witness" dropped per v1 — collides with witness.org)

---

## 1. Mission, in one line

Enable any individual with a smartphone to publish video evidence with verifiable timestamp, capture-time integrity, and probabilistic location attestation — without depending on a centralized trust authority, and without requiring anything but their phone.

Not for clout. For nobodies to document reality.

## 2. Why this matters now

- AI-generated media is collapsing the trust floor. By 2027 it will be cheap and routine to fabricate convincing video of any person at any place.
- Centralized platforms (YouTube, X, Meta) decide what reaches audiences. Their moderation is inconsistent, geopolitically captured, and opaque.
- Citizen journalists in authoritarian contexts (Iran, Russia, China, Belarus, Myanmar, Sudan, Gaza) have no neutral, low-friction way to prove "I was there." Reuters/AP-grade hardware exists but is institutional-only.
- Existing provenance projects (C2PA, ProofMode, Numbers, Truepic, Project Origin) cover pieces but none combine: device-signed at capture + immutable timestamp + probabilistic location signal + permissionless and free.
- The "public-good non-commercial" slot is real and underserved. Most existing tools are either institutional (Truepic) or chain-commercialized (Numbers).

## 3. What this is NOT

Naming the limitations explicitly is the project's integrity. Overclaiming destroys it.

- **Not proof of truth.** "This video shows what really happened" is not what we attest. We attest "this device captured this content at this time, in this geographic region, and the bits haven't changed since."
- **Not cryptographic location proof.** Geographic attestation is statistical/probabilistic. Defeatable by a sophisticated state actor with infrastructure budget. Resilient against ordinary fakery.
- **Not anti-deepfake on its own.** A deepfake played on a screen and filmed with our app gets signed as "real capture." The system raises the cost of fakery; it doesn't make fakery impossible. (Mitigations exist — sensor pattern fingerprinting, screen detection — they're imperfect.)
- **Not identity-binding by default.** Device key ≠ human identity. A user can stay pseudonymous; the attestation is "this device, this place, this time" — not "this person."
- **Not a content distribution platform.** We sign and timestamp. Discovery, audience, moderation are someone else's problem. (Probably IPFS / Bluesky / direct sharing.)

## 4. Threat model

### Defending against

- **Ordinary disinformation.** One person creating a fake to mislead online audiences. Doesn't have node infrastructure or deep technical resources.
- **AI-generated content posing as real-world capture.** GAN/diffusion-generated video uploaded as if filmed.
- **Casual content theft / re-attribution.** Someone else's video reposted as "I shot this."
- **Post-capture tampering.** Footage modified after recording (cut, recolored, deepfake-edited).

### Out of scope (this version)

- **State-level adversaries with node infrastructure.** Iran/Russia/China running thousands of nodes in target geographies to fake the location signal. Defeating this is a future research question; v0 names it as a limitation.
- **Coercion of the publisher.** Someone forced at gunpoint to sign content they didn't shoot.
- **Compromise of the user's phone.** If the device is rooted/jailbroken, the secure enclave protections fail.
- **Identity verification.** We don't bind device → human. (Some users will WANT this binding via separate identity proofs; we can support it but don't require it.)

## 5. Core technical insight

**P2P first-hop peer geography is a real, measurable signal of publisher location — defeatable by sophisticated adversaries but resistant to ordinary fakery.**

Why it works:
- In permissionless P2P networks (Ethereum, Solana, Bitcoin, libp2p-based), nodes select peers by latency optimization. Latency correlates with physical distance.
- When a node broadcasts a transaction, the peers that receive it FIRST are statistically clustered geographically near the publisher.
- A VPN that masks `whatismyip.com`-style geolocation does NOT fool this signal — unless the VPN tunnels the entire P2P stack to a remote endpoint, which is a much heavier operational ask.
- For a citizen journalist in Tehran with a phone, broadcasting through a normal node, first-hop peers will cluster in/near Iran. For a fake "Tehran video" produced in Berlin, first-hop peers will cluster in Europe.

Why it's not bulletproof:
- An attacker can pay/recruit a node operator inside the target geography to relay their broadcast as if it originated there.
- An attacker can spin up their own Tehran VPS and tunnel their P2P traffic through it.
- Nodes can lie about their self-reported coordinates.
- Latency-based location is fuzzy (~hundreds of km, not GPS-accurate).

The honest framing for users: **"this attestation costs ordinary fakers significantly more than they'll spend, and raises the bar for state-level fakery without making it impossible."** That's the value proposition. It's real even if not cryptographic.

### What strengthens the signal

- **Measure timing-of-flight to known-location anchors.** If we can ping known-good nodes (cell tower geolocation databases, IP geolocation as noisy second signal), triangulate.
- **Measure the geographic SPREAD of first hops.** A real publisher's hops cluster tightly; a fake-routed-through-VPS publisher's hops cluster around the VPS endpoint, which is also tight, but in the wrong place. Any spread inconsistency surfaces as low confidence.
- **Cross-reference with capture-time GPS** (when available) signed at the device. If signed-GPS says "Tehran" AND peer cluster says "Berlin," the inconsistency itself is information.

## 6. Architecture — three layers

```
┌──────────────────────────────────────────────────────┐
│ LAYER 3: Geographic attestation                       │
│  P2P first-hop peer cluster, timing-of-flight,        │
│  optional cross-reference to signed-GPS               │
│  → "Captured within ~X km of (lat, lon), conf: ___"   │
├──────────────────────────────────────────────────────┤
│ LAYER 2: Immutable timestamp + publish                │
│  Content hash + signed metadata posted to chain       │
│  Content bytes stored on IPFS / Arweave               │
│  → "This hash existed at this time, signed by Kₐ"     │
├──────────────────────────────────────────────────────┤
│ LAYER 1: Capture-time content authenticity            │
│  Phone secure enclave signs (sensor data, timestamp,  │
│  device key) BEFORE any software touches the bytes    │
│  C2PA Content Credentials interop                     │
│  → "These bits came out of this device's camera"      │
├──────────────────────────────────────────────────────┤
│   Phone hardware (camera + secure enclave)            │
└──────────────────────────────────────────────────────┘
```

Each layer is independently verifiable. Each layer can be defeated; defeating ALL THREE simultaneously is the threshold of a sophisticated adversary.

A viewer evaluating a piece of media gets back:
- ✅/❌ Layer 1 (capture-time signature valid)
- ✅/❌ Layer 2 (chain timestamp present, hash matches)
- 🟢🟡🔴 Layer 3 (geographic confidence)

## 7. Adjacent projects (the landscape we're entering)

| Project | Capture sig | Chain | Geography | Posture | Note |
|---|---|---|---|---|---|
| **C2PA / Content Credentials** | ✅ standard | ❌ | ❌ | Open standard, Adobe-led | The serious institutional answer. Broadcaster-focused. |
| **Project Origin** (BBC/CBC/MS) | ✅ | ❌ | ❌ | Newsroom institutional | Closed-network for news orgs. |
| **ProofMode** (Guardian Project) | ✅ | optional | ❌ | OSS mobile | Closest predecessor for citizen-journalist threat model. AGPL. Active. |
| **Numbers Protocol** | partial | ✅ | ❌ | Commercial chain | Closest to your blockchain framing. Charges per registration. |
| **Truepic** | ✅ | ❌ | ❌ | Commercial enterprise | Closed cloud verification. |
| **Starling Lab** (Stanford) | ✅ | optional | ❌ | Research/journalism | Lots of academic output, less day-1-usable code. |
| **Verify by Reuters / AP** | ✅ (camera-side) | ❌ | partial (GPS only) | Institutional hardware | Reporters only. |

**Where this project differs:**
- **Geography signal as a built-in component**, not afterthought
- **Public-good positioning** — no per-registration fees, no commercial gate
- **Citizen-journalist-first threat model**, not broadcaster-first
- **Permissionless infrastructure** — anyone can verify, anyone can run a node, no whitelist

**Where to absolutely NOT compete with adjacent projects:**
- C2PA's Content Credentials format is the right interop layer. Don't invent a new one. Wrap our signatures in C2PA so existing validators work.
- ProofMode's mobile capture work is mature. Consider forking + extending rather than rewriting.

## 8. Smallest Validating Prototype (Phase 1)

**Single question to answer:** Is the peer-geography signal even strong enough to be useful in real network conditions?

If yes → the project's differentiator is real, build the rest.
If no → the project pivots, geography becomes optional, capture+timestamp becomes the value prop.

### Scope (~16-20 hours of focused work)

1. **Capture client** — single-page web app
   - User uploads a video file
   - Client-side: SHA-256 hash, generate ed25519 keypair (stored localStorage), sign hash + metadata
   - Submit signed bundle to a testnet (Optimism Sepolia or Solana devnet — pick by gas-cost / latency)
   - ~200 lines of TypeScript

2. **Listener service** — Python or Node, runs on Ben's laptop
   - Subscribes to testnet's pending transaction pool
   - For each broadcast of our tx type, records:
     - Timestamp received
     - Set of peers that ACKed within first 200ms / 500ms / 1s
     - Each peer's self-reported coords (from chain's node directory) and IP-geolocated coords (as noisy backup)
   - Writes to local SQLite
   - ~300 lines

3. **Verifier UI** — second web page
   - Paste a tx hash, get back:
     - Layer 1: signature valid? ✅/❌
     - Layer 2: chain timestamp + hash ✅/❌
     - Layer 3: first-hop peer cluster centroid + spread, with confidence label
   - ~200 lines

### Experiments to run with the prototype

- Ben in Clifton, NJ uploads → measure first-hop cluster, expect roughly NYC metro
- A friend in (e.g.) Tel Aviv uploads → expect roughly Israel/Mediterranean
- Ben uploads through a VPN endpoint in Frankfurt → expect Frankfurt cluster (proves VPN cracks normal IP geolocation but our signal still reflects VPN endpoint)
- Ben uploads through the Tor network → expect random/global spread, low confidence
- Repeat with 5+ runs across 24-72 hours to measure variance

### Pass/fail criteria

- **Pass:** Real-publisher cluster centroid within ~500 km of true location, ≥80% of runs. VPN obviously distinguishable (cluster is at VPN endpoint, not publisher).
- **Soft pass:** ~1000 km accuracy, but consistent enough to surface as "low/medium/high confidence" labels. Project continues with honesty about resolution.
- **Fail:** Cluster is dominated by 3-5 popular nodes everywhere, signal is noise. Project pivots — geography becomes optional, capture+timestamp becomes the value.

## 9. Phased build plan beyond Phase 1

**Phase 2: Mobile-first capture (~30hrs)** — Once Phase 1 validates the signal, port capture client to native mobile. Use device secure enclave for key storage. iOS first (cleaner secure enclave story), Android close behind.

**Phase 3: C2PA interop (~20hrs)** — Wrap our signed metadata in C2PA Content Credentials format so existing validators (Adobe Content Credentials Inspector, etc.) recognize our signatures.

**Phase 4: Public testnet → mainnet (ongoing)** — Choose final chain, stand up indexer + viewer + public gateway, open source everything (license TBD; AGPL or Apache).

**Phase 5: Listener decentralization (ongoing)** — The listener/verifier service shouldn't be one server. Decentralize — multiple parties run listeners, viewers cross-reference.

**Phase 6 (research, no commitment): screen-detection / sensor-fingerprint (months)** — Active R&D area for distinguishing "real camera capture" from "screen of AI video being filmed." Imperfect, ongoing.

## 10. Funding / sustainability question

The project is positioned as non-commercial, public-good. Doesn't mean unfunded. Real options:

- **Self-funded indefinitely.** Cheap to run if hosted on existing chain infra. Cap on growth.
- **Public-goods funding.** Gitcoin Grants, Optimism RetroPGF, Protocol Labs grants, Mozilla Open Source Support, Knight Foundation. Substantial money in this lane.
- **Foundation grants.** Reporters Without Borders, Witness.org (different "Witness"!), Knight, Ford. Less common for early-stage tech, more for adoption.
- **Research grant.** Partner with Stanford Starling Lab or similar — they like co-built tools.

Do not: take VC money. Don't tokenize the protocol. Both compromise the public-good positioning.

## 11. Open questions for Ben to decide (in order of urgency)

1. **Project name.** Candidates: *Witness* (clear but conflicts with Witness.org), *Veracity*, *Geosigned*, *Origin Witness*, *Locchain*, *Testify*, *Beacon*, *TrueLocate*, *Provenance Network*, *FirstHop*. Or invent. Doesn't block prototype.

2. **Build phase 1 alone or recruit?** Solo gets you to validation faster. Recruiting (one ML/network friend, one mobile dev friend) buys you better Phase 2-3 outcomes.

3. **Time commitment realism.** Weekend warrior (~15hrs/week) vs serious side project (~25hrs/week). Affects everything downstream.

4. **Chain choice for Phase 1 prototype.** Optimism Sepolia (cheap, EVM-familiar, lots of nodes for geography signal), Solana devnet (different topology — Solana's leader-based consensus may break our peer-geography assumption; worth knowing early), Polygon (similar to Optimism), Arweave (storage-native, fewer P2P-broadcast nodes). Recommendation: Optimism Sepolia for v0.

5. **Public position.** Do you want this attached to your real name (Track A surface, plays well into recruiter visibility for technical roles) or run pseudonymously / under a project handle (cleaner for activism)? Tied to threat model — if you get state-actor attention, the answer changes.

6. **License.** Apache 2.0 (permissive, encourages adoption + commercial wraps), AGPL (copyleft, ensures derivatives stay open), MIT (simplest). Recommendation: Apache 2.0 unless you specifically want to prevent commercial wraps.

7. **Existing-project relationship.** Do you fork ProofMode and add the geography layer, or build clean? Fork is faster to mobile, but inherits their roadmap & governance. Clean is more work but full control.

## 12. Decision tree — what to do this week

**If you want fastest validation** → Build Phase 1 prototype this weekend (16-20hrs). By Monday you know if the geography signal is real.

**If you want strategic clarity first** → Spend ~4hrs reading: ProofMode's docs, C2PA spec, Numbers whitepaper, Starling Lab papers. Then decide where you fit. THEN prototype.

**If you want positioning first** → Write a short public manifesto (~1500 words) framing the problem, your approach, what you're building. Post it. Recruit collaborators.

**My recommendation:** Validation first, this weekend. The geography signal is the differentiated insight; if it doesn't hold up empirically, every other plan changes. Better to know before investing in mobile builds, manifestos, foundations, or names.

## 13. What I (Cowork) can do to help

- Build Phase 1 prototype together (TypeScript + Python — both fit the local-Python-and-web pattern we've been running)
- Read the adjacent-project source code and synthesize "where this differs in technical detail" — saves you days of reading
- Draft the manifesto when you're ready
- Maintain this design doc as it evolves — version it, capture decisions made

## 14. Working notes / scratch

*(use this section for thinking-out-loud as the project evolves)*

- 2026-05-07 — Design v0 written. Key insight: my earlier critique of "IP geolocation is too weak" missed the point — Ben's framing is about peer-network topology, which is a real signal. Pushed back on overclaim ("verifies AI slop") — that's a separate problem solved by capture-time signing, not chain.
