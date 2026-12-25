# AGENTS.md — NereidPilot

## Mandatory reading (in order)

1. NereidAI root treaty — follow it fully:
   local : `../NereidOverview/docs/treaty/AGENTS.treaty.nereidai-root.md`
   online: https://raw.githubusercontent.com/NereidAI/NereidOverview/main/docs/treaty/AGENTS.treaty.nereidai-root.md
   (read-only; never edit it from here)

This file holds only NereidPilot-specific rules. The design lives in
[`docs/design.md`](docs/design.md); the shared execution contract lives
in [`docs/contract.md`](docs/contract.md) and is the source of truth for
both Pilot and `NereidAgent`. Record decisions in those docs, not in
chat only.

## Boundaries (non-negotiable)

- **Independent product.** NereidPilot is its own repository, its own
  image (`ghcr.io/nereidai/nereidpilot`), its own release tags. It is not
  a feature of `NereidHorizon`, `NereidAgent`, `NereidLink` or
  `NereidFleet`; sibling repos are read-only (treaty §6).
- **Cloud only.** Pilot runs in the cloud / control plane. It never
  connects to EdgeX, Zenoh or DDS directly; all edge interaction goes
  through NereidLink northbound (REST/WS, `command_task`, forwarders)
  or NereidFleet APIs.
- **Plans, not commands.** Pilot emits Plans; it never invokes devices.
  Every Plan passes NereidSage evaluation before dispatch, and edge
  execution re-evaluates locally before every write.
- **No safety via LLM.** Emergency stop, obstacle avoidance and
  collision protection are deterministic and outside the model.
- **Predictor list only.** Model access is an OpenAI-compatible endpoint
  resolved from a configured predictor list (`BaseURL`, `Model`,
  `Protocol`, `ToolCalling`, timeout, max steps). No vLLM/llama.cpp
  internals, no hard-coded endpoints.

## Build baseline

- Python 3.12 (no EdgeX Python SDK constraint — Pilot is not an EdgeX
  App Service). Pin dependencies in `requirements.txt` / `pyproject.toml`.
- No `VERSION` file; git tags (`v*`, bare SemVer) are the single version
  source. Makefile builds locally only — never pushes.
- Air-gapped by design: public image coordinates only; no internal
  registry hostname in tracked files.

## Verification before completion

- Contract tests: Plan envelope schema, meta-tool catalogue, Sage
  evaluation contract, audit field parity with `NereidAgent`.
- `make test` (unit + lint + type check).
- No secrets in the repo; operator tokens come from env/secret store
  at runtime.
