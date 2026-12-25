<!-- Copyright (C) 2026 NereidAI; SPDX-License-Identifier: Apache-2.0 -->

# Coding Agent Prompt — NereidPilot

You are implementing **NereidPilot**, the cloud-side planning product of
the Nereid suite. Read these first, in order:

1. `../NereidOverview/docs/treaty/AGENTS.treaty.nereidai-root.md`
   (root treaty — read-only, never edit it from here).
2. `AGENTS.md` (this repo's boundaries — non-negotiable).
3. `docs/design.md` (design — source of truth for scope).
4. `docs/contract.md` + `contracts/` (shared execution contract — you
   OWN it; `NereidAgent` implements it, never redefines it).

## What you build

A **cloud-only, independent Python 3.12 service** (FastAPI) that turns
intents from business applications (NereidHorizon, NereidFleet,
third-party apps) into Plans, evaluates every Plan through
NereidSage, and dispatches approved Plans through NereidLink
northbound (`command_task` / forwarders). Pilot decides **what to do**.

## Hard boundaries

- **Never connect to EdgeX, Zenoh or DDS.** All edge interaction goes
  through NereidLink northbound or NereidFleet APIs.
- **Plans, not commands.** Never invoke devices. Every Plan passes
  Sage `evaluate` before dispatch; edge re-evaluates locally before
  every write.
- **Predictor list only.** Model access is an OpenAI-compatible
  endpoint resolved from a configured predictor list
  (`BaseURL`, `Model`, `Protocol`, `ToolCalling`, timeout, max steps),
  per-call RBAC with user-token passthrough. No hard-coded endpoints,
  no vLLM/llama.cpp internals.
- **No safety via LLM.** Emergency stop and safety interlocks are
  deterministic and outside the model.
- **No sibling imports.** Sibling repos are read-only; never import
  their code.

## First cut (v0.0.1 minimum)

1. `POST /plans` — intent → Plan (schema in `contracts/plan-envelope.schema.json`).
2. Sage gate: every Plan evaluated before dispatch; denied Plans are
   never dispatched.
3. Dispatch skeleton through Link `command_task`, accepted against a
   mock robot. Real-hardware smoke in v0.0.2.
4. Read-only analysis: edge status, model quality (Forge), connection
   quality (Link).
5. Audit log with `plan_id` correlation; Helm chart; OIDC client
   `nereidpilot`.

## Verification

- Contract tests: Plan schema, meta-tool catalogue, Sage evaluation,
  audit parity with `NereidAgent`.
- `make test` (unit + lint + type check). No secrets in the repo.
- Commit with `git commit -s` (DCO sign-off). Draft PRs by default.
