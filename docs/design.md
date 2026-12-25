<!-- Copyright (C) 2026 NereidAI; SPDX-License-Identifier: Apache-2.0 -->

# NereidPilot Design

Design for the cloud-side planning product of the Nereid suite.
Status: **design only** (2026-12-25, Asia/Shanghai).

## 1. Goals

1. **Cloud intent planning.** Turn natural language or structured tasks
   from business applications (NereidHorizon, NereidFleet, third-party
   apps) into a Plan: steps, target devices/capabilities, constraints,
   expected results.
2. **Orchestration over Link/Fleet.** Dispatch Plans through NereidLink
   northbound (`command_task`, forwarders) and NereidFleet APIs; track
   Link command lifecycle (`QUEUED | DELIVERED | SUCCEEDED | FAILED |
   TIMEOUT | NOT_CONNECTED | EXPIRED`) and report back.
3. **Read-only analysis.** Edge status, model quality (NereidForge
   evaluation reports), connection quality (NereidLink), and
   collected-data impact — computed by deterministic services, explained
   by the model.
4. **Contract ownership.** Own the shared execution contract
   (Plan envelope, meta-tool catalogue, Sage gate, audit) that
   `NereidAgent` implements. Pilot is the source of truth; Agent
   cross-references, never redefines.

## 2. Boundaries

- Pilot never connects to EdgeX, Zenoh or DDS. All edge interaction is
  via NereidLink northbound or NereidFleet APIs.
- Pilot emits Plans; it never invokes devices. Every Plan passes
  NereidSage evaluation before dispatch; edge execution re-evaluates
  locally before every write (double gate).
- Pilot uses cloud predictors from a configured predictor list
  (OpenAI-compatible endpoints, per-call RBAC, user-token passthrough).
  `NereidAgent` uses local predictors only — see contract §5.
- No safety via LLM. Emergency stop and safety interlocks are
  deterministic and outside the model.

## 3. Call flow

```
Caller (Horizon / Fleet / business app)
  └─ POST /plans (intent) ──▶ Pilot: plan + model (predictor list)
                                │
                                ▼ Sage.evaluate(plan) ── allow / deny / confirm
                                ▼ (only allow / confirmed)
  Dispatch via Link command_task / forwarder ──▶ NereidAgent (edge)
                                │
                                ▼ local Sage re-evaluate before write
                                ▼ Device Connect meta-tools → device
  Link lifecycle + telemetry ──▶ Pilot: status, retry, report, audit
```

## 4. Release shape (v0.0.1 minimum)

Pilot must ship in v0.0.1 (overall release date may slip). Minimum cut:

- Plan generation (read-only analysis + Plan draft) over Link northbound.
- Sage gate on every Plan; no dispatch of un-evaluated Plans.
- Dispatch skeleton through Link `command_task`, accepted against a
  mock robot; real-hardware smoke in v0.0.2.
- Helm chart, OIDC client (`nereidpilot`), audit log.
- **Test UI (v0.0.1 only):** a single static page served by the API
  itself (`GET /`) for early testing and first experience — submit an
  intent, see the Plan, Sage verdict, dispatch status and audit trail.
  It is not a product UI: no frontend build, no Horizon replacement.
  The canonical operator UI remains NereidHorizon/Sphere; this page is
  deleted or superseded once Horizon integration lands.

## 5. Non-goals

- EdgeX App Service, Device Connect execution (NereidAgent).
- Rule decisions (NereidSage), stream processing (eKuiper / Link).
- Model training or inference serving (NereidForge / NereidInference).
- Real-time control loop (NereidRobot / Nav2).
