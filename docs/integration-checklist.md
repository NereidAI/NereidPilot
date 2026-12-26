# Integration checklist: what each sibling must provide

Pilot is cloud-only and emits Plans; it never touches EdgeX/Zenoh/DDS
directly. Every live integration below is blocked until the named
product confirms the contract. Pilot-side env switches are listed so
the owner can enable each integration without a code change.

## 1. NereidSage (gate)

- [ ] An active Sage decision bound to Pilot (decision id + version).
- [ ] Confirm the evaluate contract: `POST /api/v1/sage/decisions/{id}/evaluate`
      with `{input, dry_run, trace}` — what `input` shape Pilot must send
      (whole Plan envelope? steps only?) and the verdict output shape
      (`result`, `decision_id`, `version`, `trace_ref`).
- [ ] Confirm `dry_run` semantics for the cloud gate vs. the edge
      re-evaluation.
- Pilot side: `SAGE_BASE_URL` enables `HttpSageClient`; unset keeps
  `FakeSageClient`. Current client posts to `{base}/evaluate` — the
  decision-id path above is the real one and must replace it.

## 2. NereidLink (northbound dispatch)

- [ ] Confirm the tenant and auth principal Pilot must use for
      `POST /v1/tenants/{tenant}/command-tasks` (idempotency key rules).
- [ ] Confirm the Plan → batch request mapping: `name`, `direction`,
      `params`, `timeout_ms`, `group_id`, `device_ids`.
- [ ] Confirm lifecycle truth: how `QUEUED / DELIVERED / SUCCEEDED /
      FAILED / TIMEOUT / NOT_CONNECTED / EXPIRED` map to the task status
      from `GET /v1/tenants/{tenant}/command-tasks/{task}`.
- Pilot side: `LINK_BASE_URL` enables `HttpLinkDispatcher`; unset
  keeps `MockLinkDispatcher`. Current client posts to
  `{base}/command_task` — the tenant-scoped path above is the real one.

## 3. NereidSphere (NS) + NereidIdentity (SSO mode 1)

- [ ] Register `nereidpilot` as a mode-ns product; issue
      `NS_CLIENT_ID` / `NS_CLIENT_SECRET`.
- [ ] Provide a live NS instance for `NS_BASE_URL`; confirm
      `/auth/enter/nereidpilot` mints single-use, audience-bound
      tickets and that `to` must be a same-origin relative path.
- [ ] Confirm the identity claims Pilot receives (`sub`, email,
      preferred_username, roles) — Pilot's `verify_ticket` already
      matches `POST /api/v1/auth/ticket/verify` with
      `X-NS-Client-Id` / `X-NS-Client-Secret`.
- NereidIdentity is behind NS only; Pilot never talks OIDC directly.
- Pilot side: `SSO_MODE=ns` + `NS_BASE_URL` / `NS_CLIENT_ID` /
  `NS_CLIENT_SECRET` / `PILOT_SESSION_SECRET`.

## 4. NereidAgent (edge)

- [ ] Accept the Plan envelope `schema_version: 1` exactly as in
      `contracts/plan-envelope.schema.json`; reject unknown versions.
- [ ] Re-evaluate locally before every write (cached decision
      versions expire; expired rules block writes).
- [ ] Local predictors only (localhost/LAN); cloud endpoints are
      forbidden by policy. `max_steps ≤ 3`.
- [ ] Audit parity: same `plan_id`, Sage decision id + version,
      device, confirmation-token presence, result, timestamp.
- Joint smoke: Plan → Link `command_task` → Agent execution, with
  `confirm_required` held until a human confirms.

## 5. Predictor provider (cloud model)

- [ ] An OpenAI-compatible endpoint (BaseURL, Model, Protocol,
      ToolCalling, timeout, max steps) on the predictor list
      (`NEREIDPILOT_PREDICTORS`).
- [ ] Confirm tool-calling support for the four meta-tools; Pilot's
      `PredictorClient` sends `tools` + `tool_choice: auto` and falls
      back to the deterministic draft on any failure.

## Pilot-side prerequisites (all integrations)

- `DATABASE_URL` (PostgreSQL) + migrations applied via
  `python -m nereidpilot.migrate up` — never auto-migrated at startup.
- `PILOT_VERSION` for the OpenAPI/Swagger version string.
- No secrets in the repo; operator tokens come from env/secret store.
