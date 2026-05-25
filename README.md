# media-auth — Phase 1 Prototype

**Status:** Phase 1 build kickoff 2026-05-08. Single question this prototype answers: **is the P2P first-hop peer geography signal strong enough to be useful in real network conditions?**

If yes → the project's differentiator is real, build the rest (Phase 2+).
If no → pivot, geography becomes optional, capture+timestamp becomes the headline.

## Repo layout (per `docs/prototype-scope-v1.md`)

```
client/      Capture client SPA — TypeScript
verifier/    Verifier SPA — TypeScript
listener/    Listener service — Python 3.11 + FastAPI
tools/       Phase 1 measurement scripts
infra/       Hetzner VPS setup notes
docs/        Specs and threat model
scripts/     Setup scripts (geth, geoip, etc.)
```

## Quick links

- [Phase 1 Spec (prototype-scope-v1.md)](docs/prototype-scope-v1.md) — buildable spec, replaces design-v0 §8
- [Original Design (design-v0.md)](docs/design-v0.md) — keep for trail
- [Threat Model — Phase 1 honesty doc](docs/threat-model-phase1.md) — what this prototype does NOT prove
- [Experiments Log](docs/experiments-log.md) — populated as runs happen

## License

AGPL-3.0 (see [LICENSE](LICENSE)). The mission is to remain a public good; copyleft prevents closed enterprise wrapper forks.

## Decision log

- 2026-05-08: chain = Ethereum Sepolia (devp2p gossip); not Optimism (sequencer-based, no peer signal)
- 2026-05-08: two listeners (Ben's laptop + Hetzner Frankfurt) for listener-bias separation
- 2026-05-08: AGPL-3.0 chosen over Apache 2.0
- 2026-05-08: project name TBD (Witness conflicts with witness.org); using `media-auth` as placeholder
