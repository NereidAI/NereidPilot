# New Intent → Plan: Principle

How a user intent becomes a Plan in NereidPilot, and why. This is the
mechanism behind the Plan Console's "New intent" form. It describes
the v0.0.1 implementation; Sage and Link transports are still stubs
(see §6).

## 1. The pipeline

```
intent (natural language / structured)
  └─ draft_steps()        meta-tool catalogue lookup
  └─ build_plan()         envelope assembly + schema validation
  └─ Sage.evaluate()      gate verdict (allow / deny / confirm_required)
  └─ dispatch policy      only "allow" is dispatched
  └─ audit                plan + audit rows in PostgreSQL
```

The UI form (`POST /plans`) is only a trigger. The principle is that
**an intent never reaches a device directly**: it must become a Plan
envelope first, pass the Sage gate, and only then be dispatched
through NereidLink `command_task`. Free-text cloud instructions are
not executable.

## 2. Steps come from the meta-tool catalogue

`draft_steps()` maps the intent onto the four meta-tools in
`contracts/meta-tools.json`:

| Intent signal | Step(s) | Read-only |
|---|---|---|
| "invoke / turn on / set / 调用 / 开启" | `list_devices` → `invoke_device` | write |
| "function / 功能" | `get_device_functions` | read |
| "list / device / 列出 / 设备" | `list_devices` | read |
| anything else | `describe_fleet` | read |

`read_only` is taken from the catalogue at step-build time
(`step_for()`), never decided by the planner or a model. A write step
always carries `confirmation_required=true`. If a step's
`read_only` disagrees with the catalogue, `build_plan()` raises —
the model can never redefine what counts as a write.

## 3. The Plan envelope

`build_plan()` assembles the contract (§1 of `docs/contract.md`):

- `plan_id` — audit correlation key end-to-end.
- `schema_version` — 1; the edge rejects unknown versions.
- `issued_by` — always `nereidpilot`.
- `sage_evaluation` — the Sage verdict, pinned to a decision version.
- `steps[]` — ordered, with `read_only` / `confirmation_required`.
- `constraints` — `max_steps ≤ 3`, deadline, `local_model_only=true`
  (edge bounds; the edge model may only fill parameters, never re-plan).
- `model` — `{predictor_id, endpoint_class}` when a predictor is
  configured; omitted in the deterministic path.

Validation is done against
`contracts/plan-envelope.schema.json` before the Plan leaves Pilot.
A Plan that fails the schema never reaches dispatch.

## 4. The Sage gate (double evaluation)

Every Plan is evaluated **before** dispatch. The verdict is attached
to the Plan, and the dispatch policy is:

| Verdict | Dispatched? |
|---|---|
| `allow` | yes, via Link `command_task` |
| `confirm_required` | no — held until a human confirms |
| `deny` | no — never |

The edge re-evaluates locally before every write (cached decision
versions expire; expired rules block writes). Cloud approval does not
imply edge permission.

## 5. Dispatch and audit

Dispatch goes through NereidLink northbound `command_task` only —
never a direct EdgeX/Zenoh/DDS call. The Link command lifecycle
(`QUEUED | DELIVERED | SUCCEEDED | FAILED | TIMEOUT | NOT_CONNECTED |
EXPIRED`) is the delivery truth.

Every invocation is persisted in PostgreSQL (`plans` +
`audit_records`): `plan_id`, Sage decision id + version, device,
confirmation-token presence, result, and timestamp — the same fields
NereidAgent records on the edge, so Horizon can trace the chain by
`plan_id`.

## 6. What v0.0.1 does not do yet

- **Predictor calls.** `config.load_predictors()` reads the
  predictor list (`BaseURL`, `Model`, `Protocol`, `ToolCalling`,
  timeout, max steps), but the planner is still deterministic
  keyword matching. Model-driven parameter filling is a later slice;
  the draft is always built from the catalogue, so `read_only` and
  confirmation flags cannot be invented by a model.
- **Real Sage.** `FakeSageClient` returns `allow` for read-only
  Plans, `confirm_required` for writes, `deny` when `max_steps > 3`.
  The real `evaluate` HTTP client is not wired yet.
- **Real Link.** `MockLinkDispatcher` returns `QUEUED`. The real
  `command_task` transport is not wired yet; real-hardware smoke is
  v0.0.2.
- **SSO.** `SSO_MODE=local` is the break-glass dev identity
  (`admin / admin@nereidai.local`). The NS ticket exchange
  (`/auth/ns-callback` → server-to-server verify → JIT user →
  session cookie) is implemented but not integration-tested against
  a live NereidSphere.
