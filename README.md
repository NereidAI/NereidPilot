<!-- Copyright (C) 2026 NereidAI; SPDX-License-Identifier: Apache-2.0 -->

# NereidPilot

> **Status: design only.** No implementation yet. This repository is the
> cloud-side planning product of the Nereid suite and the owner of the
> shared execution contract that `NereidAgent` (edge) implements.

## In one sentence

> **NereidPilot decides what to do; NereidAgent decides how to do it;
> NereidSage decides whether it may be done.**

## What it is / is not

| In scope | Out of scope |
|---|---|
| Cloud intent planning: natural language / structured task → Plan | Direct device access (EdgeX / Zenoh / DDS) |
| Cross-product orchestration over NereidLink northbound and NereidFleet APIs | Real-time control loop (Nav2 / DDS stays on the robot) |
| Read-only analysis: edge status, model quality (Forge), connection quality (Link) | Rule decisions — that is NereidSage's Zen JDM |
| Plan dispatch through NereidLink `command_task` / forwarders | Stream processing, windows, aggregations |
| Model selection from a cloud predictor list (OpenAI-compatible endpoints) | Safety decisions via LLM — e-stop stays deterministic |

## Where to start

1. [`AGENTS.md`](AGENTS.md) — repo rules and boundaries (read first).
2. [`docs/design.md`](docs/design.md) — the full design.
3. [`docs/contract.md`](docs/contract.md) — the shared execution contract
   (Plan envelope, meta-tool catalogue, Sage gate, audit). **This file is
   the source of truth; `NereidAgent` cross-references it, never redefines it.**
4. [`contracts/`](contracts/) — machine-readable schemas.

## Position in the suite

`NereidPilot` is a peer product of `NereidForge`, `NereidLink`,
`NereidFleet` and `NereidHorizon`: its own repository, its own image
(`ghcr.io/nereidai/nereidpilot`), its own release tags, its own OIDC
client. Sibling repos are read-only; Pilot never imports their code.

## License

Apache License, Version 2.0. See [`LICENSE`](LICENSE) and
[`NOTICE`](NOTICE) for the license and attribution notices.
