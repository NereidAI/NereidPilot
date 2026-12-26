# Ultimate acceptance: robot patrol scenario

Status: acceptance target (2026-12-25, Asia/Shanghai). Not yet
implemented end-to-end. This is the scenario the whole integration
is judged on; mock-only runs do not count.

## 1. The scenario (as stated by the owner)

A cloud business application issues a natural-language command, e.g.:

> "Send robot R1 to destination D for inspection: navigate autonomously,
> record video en route, take a photo at the destination, return to
> the start point, then charge itself."

The edge receives the instruction, plans and executes autonomously
(local model only), keeps working while disconnected, and uploads the
process record after reconnection. The architecture must serve
arbitrary user applications, not one hard-coded demo.

## 2. Target chain

```
Business app (cloud)
  └─ natural-language intent
       └─ NereidPilot: Plan envelope (steps, constraints, Sage gate)
            └─ NereidLink northbound (command_task)
                 └─ NereidAgent (edge): local model loop, meta-tools
                      └─ Device Connect: navigate / record / photo /
                         return / charge
                      └─ audit + process record (offline queue)
                            └─ upload on reconnect → Pilot / Horizon
```

## 3. What exists today

- Pilot: intent → Plan, Sage gate (real `decisions/{id}/evaluate`
  shape), Link `command-tasks` client, confirmation token, audit.
- Agent: local model loop (`max_steps ≤ 3`), four meta-tools via
  Device Connect, one-time confirmation token, local Sage
  re-evaluation (fail-closed), `audit.jsonl` parity fields.
- Link: `command-tasks` batch API (name / params / timeout_ms /
  device_ids).

## 4. Gaps to close (acceptance blockers)

1. **Multi-step Plan.** The patrol Plan needs ≥5 ordered steps
   (navigate, record, photo, return, charge). Today Pilot drafts
   two `invoke_device` steps and the edge cap is `max_steps ≤ 3`.
   Decide: raise the edge cap for this scenario, or split into
   chained Plans with a parent `plan_id`.
2. **Grounding.** `device_id` / function arguments must come from a
   fresh device/function listing (Link or Agent report), never from
   a model guess. `unknown` placeholders are not acceptable.
3. **Offline autonomy.** Agent must queue execution + audit records
   while offline and flush them on reconnect; Pilot must accept
   late audit uploads keyed by `plan_id`.
4. **Media handling.** Recording/photo artifacts need a defined
   storage + upload path (Link forwarder or object store); the Plan
   envelope currently carries no artifact references.
5. **Confirmation UX.** Write Plans need a UI confirm + token
   resubmission; Sage re-evaluates on the confirmed Plan.
6. **Genericity.** The same chain must serve a non-robot app (e.g.
   a sensor read) with no code change — meta-tools only, no
   scenario hard-coding in Pilot or Agent.

## 5. Acceptance criteria

- [ ] A natural-language patrol intent produces a Plan whose steps
      are grounded in a real device/function listing.
- [ ] Sage `confirm_required` holds the Plan; a human confirmation
      with a token re-evaluates and dispatches.
- [ ] Link delivers the Plan; Agent executes locally, re-evaluates
      before every write, and records every step.
- [ ] Disconnect during execution: Agent keeps going, queues the
      process record, uploads it on reconnect.
- [ ] Audit parity: Pilot and Agent records for the same `plan_id`
      match on decision id + version, device, token presence,
      result, timestamp.
- [ ] A second, unrelated intent (e.g. sensor read) runs through
      the same chain with no code change.
