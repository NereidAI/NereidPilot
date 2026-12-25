<!-- Copyright (C) 2026 NereidAI; SPDX-License-Identifier: Apache-2.0 -->

# Shared Execution Contract (Pilot ↔ Agent)

This document is the **single source of truth** for the execution
contract shared by `NereidPilot` (cloud, plans) and `NereidAgent`
(edge, execution). `NereidAgent` cross-references this file; it must
not re-define the contract in its own docs or code. Changes go through
this repo first, then Agent adopts the new version.

## 1. Plan envelope

A Plan is the only object the edge accepts from the cloud. Free-text
cloud instructions are not executable; they must be turned into a Plan
by Pilot first. Schema: [`../contracts/plan-envelope.schema.json`](../contracts/plan-envelope.schema.json).

Required fields:

| Field | Meaning |
|---|---|
| `plan_id` | Unique id; audit correlation key end-to-end. |
| `schema_version` | Contract version; edge rejects unknown versions. |
| `issued_by` | Always `nereidpilot` for cloud Plans. |
| `sage_evaluation` | `{decision_id, version, result, trace_ref}` — the Sage gate verdict, pinned to a decision version. |
| `steps[]` | Ordered steps: `{step_id, tool, args, read_only, confirmation_required}`. |
| `constraints` | `{max_steps, deadline, local_model_only}` — edge bounds. |
| `model` | `{predictor_id, endpoint_class}` — cloud or local predictor, resolved per call. |

## 2. Meta-tool catalogue

The four Device Connect meta-tools are the LLM-facing surface on both
sides. Catalogue: [`../contracts/meta-tools.json`](../contracts/meta-tools.json).

| Tool | Read-only | Notes |
|---|---|---|
| `describe_fleet` | yes | Fleet counts by type/location. |
| `list_devices` | yes | Filter by `device_type`, `location`. |
| `get_device_functions` | yes | Functions for a device. |
| `invoke_device` | **no — write** | Physical actuation. Requires confirmation token + local Sage re-evaluation. |

`read_only` is decided by the catalogue, not by the model. Anything
not read-only is a physical write.

## 3. Sage gate (double evaluation)

- Pilot evaluates every Plan via Sage `evaluate` before dispatch.
- Edge re-evaluates locally before every write (cached decision
  versions expire; expired rules block writes).
- Cloud approval does not imply edge permission. A Plan is executable
  only when both evaluations allow it.

## 4. Dispatch

Cloud dispatch goes through NereidLink northbound `command_task` /
forwarders — never a direct EdgeX call, never a direct HTTP run
endpoint. Link command lifecycle is the delivery truth.

## 5. Edge model policy

`NereidAgent` accesses **local predictors only** (localhost / LAN /
local inference). Cloud model endpoints are forbidden by deployment
policy. The local model fills Plan parameters and selects among
pre-approved tools; it does not re-plan. Standard steps execute
deterministically; the local model intervenes only on ambiguity or
exception. `max_steps` ≤ 3 at the edge.

## 6. Audit parity

Both sides record, per invocation: `plan_id`, `sage decision_id +
version`, `device_id`, confirmation token presence, result, and
timestamp. Horizon traces the full chain by `plan_id`.
