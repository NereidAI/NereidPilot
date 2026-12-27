<!-- Copyright (C) 2026 NereidAI; SPDX-License-Identifier: Apache-2.0 -->

# Capability, Mission and Shared Vector Contracts

This directory is the **single normative owner** of the cross-product
execution contracts introduced by agentic-foundation v0.0.1
(`00-contract.md`). `NereidPilot` owns these files; `NereidAgent`,
`NereidFleet`, `NereidLink`, `NereidEdge` and `NereidSage` implement
them and must not create competing normative copies.

The Plan envelope and the meta-tool catalogue live one directory up:

- [`../plan-envelope.schema.json`](../plan-envelope.schema.json) — latest
  Plan envelope, `schema_version: 2`;
- [`../plan-envelope-v1.schema.json`](../plan-envelope-v1.schema.json) —
  frozen v1 validation target for stored historical Plans;
- [`../meta-tools.json`](../meta-tools.json) — five meta-tools, catalogue
  document version `2`.

## Version axes (do not collapse)

| Axis | Coordinate / current | Compatibility rule |
|---|---|---|
| Plan envelope | `schema_version: 2` (integer major) | Structural or gate-semantic change requires a new integer major; unknown majors are rejected. Version 1 stays valid only against the frozen schema. |
| Capability catalog | `robot-capabilities/v1`, file `1.0.0`; `media-capabilities/v1`, file `1.0.0` | Additive capabilities/optional fields = minor; remove/rename/change units/risk/tighten semantics = major. |
| Mission package | `mission/v1` | Required step/state/policy semantics change = new schema major; additive optional fields remain compatible within v1. |
| Delivery envelope | `nereid.delivery/v1` | Wrapper/auth/correlation incompatibility = new major. |
| Agent event | `nereid.event/v1` | Event type or required correlation change = new major. |
| Artifact manifest | `nereid.artifact/v1` | Required storage/hash/upload semantics change = new major. |
| Audit event | `audit_version: 2` | Required audit-field or correlation change = new integer. |

Every audit/event record carries the exact catalog coordinate and file
version used (`robot-capabilities/v1@1.0.0`) and the Mission schema
coordinate (`mission/v1`). The Mission package has no separate SemVer axis
in v0.0.1.

## File inventory

| File | Purpose |
|---|---|
| `robot-capabilities-v1.json` | Standard mobile-robot capabilities: reads `status.battery`, `status.pose`, `navigation.status`; writes/stops `locomotion.velocity` (angular parameter `wz_radps`, radians/second), `locomotion.stop`, `posture.set`, `navigation.goal`, `navigation.cancel`; `emergency_stop` is discovery/audit-only and forbidden in Plan/Mission steps. |
| `media-capabilities-v1.json` | Generic artifact capabilities: `media.capture_still`, `media.record_clip`, `artifact.collect_logs`. |
| `mission-v1.schema.json` | Mission package v1: correlation, authorization, budget, policy, ordered steps; forbids `risk: "safety"` and the `emergency_stop` capability in steps. |
| `delivery-envelope-v1.schema.json` | Cloud-to-edge operation envelope v1. `agent.mission` payloads are Mission objects directly (no nested `plan` wrapper); the legacy `{"plan": ...}` wrapper survives only for `agent.plan` compatibility. |
| `agent-event-v1.schema.json` | Event envelope v1 with the full required event-type vocabulary. |
| `artifact-v1.schema.json` | Artifact manifest v1: SHA-256, size, retention, storage reference and chunk-upload metadata. |
| `audit-event-v2.schema.json` | Audit parity record v2: full correlation id set, capability/hash/risk/version fields, redacted `wire_reference`, `artifact_refs`; raw secret-bearing keys are rejected. |
| `vectors/canonical-hash.json` | Canonical hash vectors: known-good literal, reordered keys, default normalization, vendor rendering, angle wrapping to `(-pi, pi]`, mutated parameters, unknown/missing parameters, non-callable `emergency_stop`. |
| `vectors/capability-catalog.json` | Catalog coordinates, neutral discovered-device fixtures, Plan v2 valid/invalid examples, the stored Plan v1 fixture, and two-brand adapter render fixtures. |
| `vectors/mission-examples.json` | Valid mixed-step Mission and forbidden `emergency_stop` Mission; delivery envelopes (valid Mission, wrong wrapper, legacy Plan wrapper); accepted/failed/safety-paused/terminal events; artifact manifest; audit v2 examples. |
| `vectors/state-mapping.json` | Canonical goal state ↔ NereidRobot GoalStatus ↔ NereidFleet JobState table. |

## Meta-tool Option B (five tools)

`describe_fleet`, `list_devices`, `get_device_functions`,
`query_device`, `invoke_device`.

- `query_device` is the read-only capability query
  (`{device_id, capability, args}`): always `read_only: true`,
  `confirmation_required: false`, no token and no Sage gate. It requires
  Plan `schema_version: 2`.
- `invoke_device` remains permanently `read_only: false`; its
  `confirmation_required` is derived from the versioned capability policy
  or the legacy write default. The v2 inner field is `args`; the v1
  `params` alias is normalized only for accepted legacy calls.
- A model-supplied step flag that disagrees with the catalogue or schema
  is rejected; unknown capability names never become read-only merely
  because the model marks a step read-only.

## Canonical hash

For one capability call:

```text
canonical_hash = sha256_hex(
  canonical_json({"capability": <id>, "device_id": <id>, "params": <normalized params>})
)
```

Rules: finite JSON numbers only; unknown parameters rejected; defaults
and unit/SI normalization applied before hashing; angles normalized to
`(-pi, pi]`; vendor payload bytes, secrets, tokens, timestamps and
transport-specific ids are excluded. The Pilot implementation lives in
[`../../nereidpilot/capabilities.py`](../../nereidpilot/capabilities.py)
(stdlib-only constrained JCS-like encoder). The vector file publishes
both the exact canonical strings and their independently computed
hashes; sibling products must match them.

## Extension rules

1. Additive optional fields/capabilities within a major coordinate are
   minor file versions and must update the vector fixtures and this
   inventory in the same change.
2. Never rename a parameter, change a unit or range, tighten/loosen risk,
   or alter canonicalization under an existing version; mint a new major
   coordinate instead.
3. All fixture ids are neutral (`dev-neutral-01`, `mission-vector-001`,
   ...). Patrol-specific values belong in profile/fixture directories,
   never in these normative vectors.
4. Validate changes with the repository gate from the product root:
   `make test` (ruff + strict mypy + pytest). The contract test module
   `tests/test_capability_contracts.py` parses every schema, validates
   every positive/negative example, enforces catalogue/schema enum parity
   and checks every published hash and mapping.
