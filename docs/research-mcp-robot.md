# Research (batch 2): MCP and robot actuation

Status / placement: This is a **separate second-batch file**. At the time of
writing, `docs/research-tool-grounding.md` was not present in the working
tree, so this batch is recorded here rather than appended to a missing file.
It does not re-litigate batch 1 (LLM tool grounding / HITL / planning loops);
it covers the physical-actuation layer those patterns would sit on.

Rules honoured: primary sources only — official MCP documentation/spec
(`modelcontextprotocol.io`, the `modelcontextprotocol/modelcontextprotocol`
and `modelcontextprotocol/servers` repos), official ROS 2 documentation
(`docs.ros.org`), and first-party ROS 2 framework repos (Nav2, MoveIt 2).
No blog summaries, tutorials, or third-party write-ups were used. Where a
claim is a synthesis across sources, it is labelled as such.

## A. MCP: tools / resources / prompts, discovery, confirmation

### A1. Primitives and who controls them

| Primitive | Meaning | Control | Discovery / invocation |
|---|---|---|---|
| Tools | Executable functions; may write, call APIs, trigger logic. | Model | `tools/list`, `tools/call` |
| Resources | Passive, read-only data for context (files, schemas, API docs). | Application | `resources/list`, `resources/templates/list`, `resources/read` |
| Prompts | Parameterised instruction templates. | User | `prompts/list`, `prompts/get` |

Source: MCP docs, "Understanding MCP servers" — control table and
definitions: https://modelcontextprotocol.io/docs/2026-07-28/learn/server-concepts.md
(and the same table in the spec repo:
https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/docs/2026-07-28/learn/server-concepts.mdx)

### A2. Discovery is dynamic and list-based; the model does not invent tools

- `server/discover` advertises protocol versions and capabilities
  (tools / resources / prompts, `listChanged`, `subscribe`) before other
  requests. Every request also carries `_meta` with protocol version and
  client capabilities.
- `tools/list` returns name, title, description, `inputSchema` (JSON
  Schema) and optional `outputSchema`; `tools/call` executes by exact name
  with arguments conforming to that schema.
- Hosts aggregate `tools/list` from every connected server into one
  registry exposed to the model; the model then calls tools, and the host
  routes the call to the right server.
- Change notifications (`notifications/tools/list_changed`) are opt-in via
  `subscriptions/listen`; clients re-list on notification. Freshness is
  best-effort, so polling/re-listing is still required.

Source: MCP docs, "Architecture overview":
https://modelcontextprotocol.io/docs/2026-07-28/learn/architecture.md
(Discovery, Primitives, Tool Discovery/Execution, Notifications sections.)

Implication for grounding: a `device_id` or tool name is only valid if it
came from a fresh `tools/list` / `resources/*` response in the current run.
A cached or LLM-invented identifier is not grounded.

### A3. Resources are the live-state channel; tools are the actuation channel

- Resources are application-driven, read-only context; clients decide how
  to select, embed, or search them. Resource templates
  (`uriTemplate` with `{placeholders}`) plus `completion/complete`
  suggest valid parameter values (e.g. airport codes) without requiring
  the model to know the format.
- Tools are model-controlled, schema-validated, and may require user
  consent before execution.

Source: server-concepts.md, Resources and Tools sections (above).

For NereidPilot this maps cleanly: live device state should be a
resource/template read (or a Link northbound query), not a tool argument
the LLM guesses; actuation should be a separate, gated tool call.

### A4. Human confirmation: elicitation, not a magic safety flag

- Elicitation is a client feature: a server pauses a `tools/call` and
  returns an `InputRequiredResult` with `elicitation/create` requests
  (form mode with a JSON-schema form, or URL mode for out-of-band
  credentials/OAuth). The client shows a UI, the user accepts / declines /
  cancels, and the client retries the original call with
  `inputResponses` and the server's opaque `requestState`.
- The canonical example is a booking confirmation (confirm boolean plus
  preferences). Sensitive data (passwords, tokens, payment credentials)
  must not be requested in form mode; URL mode keeps it out of the
  client/LLM context.
- At the host level, MCP expects approval dialogs, permission settings
  for pre-approved safe operations, UI tool listing, and activity logs
  for tool executions.

Source: MCP docs, "Understanding MCP clients":
https://modelcontextprotocol.io/docs/2026-07-28/learn/client-concepts.md
(Elicitation flow and example) and server-concepts.md (User Interaction
Model for tools).

### A5. Tool annotations are hints, not enforcement

The reference Filesystem server sets `readOnlyHint`, `idempotentHint`,
`destructiveHint`, and `openWorldHint` on every tool so clients can
distinguish reads from writes, retry safety, and destructive operations.
The spec note in the README warns that `idempotentHint` /
`destructiveHint` are only meaningful when `readOnlyHint` is false.

Source: https://github.com/modelcontextprotocol/servers/blob/main/src/filesystem/README.md
(Tool annotations table and note).

Consequence: Pilot/Sage must treat annotations as advisory. A
`destructiveHint: true` tool still needs a gate; a `readOnlyHint: true`
tool still needs argument validation (e.g. a path or device_id the LLM
invented).

## B. Robot control: plan vs. command, live state, confirmation

### B1. ROS 2 splits communication into three shapes — and they map to MCP

| ROS 2 interface | Shape | MCP analogue |
|---|---|---|
| Topics | Publish/subscribe, continuous, one-way, no result, no cancellation | Resource stream / notification |
| Services | Request/response, short, synchronous, result, no cancellation | Read-only tool / query |
| Actions | Goal/feedback/result, long-running, cancellable, feedback during execution | Long-running gated tool call |

Source: ROS 2 Documentation, "Interfaces (topics, services, actions)":
https://docs.ros.org/en/rolling/ROS-Framework/Interfaces-Topics-Services-Actions.html
and "About Actions": https://docs.ros.org/en/rolling/Concepts/Basic/About-Actions.html
(Action = long-running RPC with feedback and cancel/preempt; services
must return quickly and should not be used for long-running work.)

### B2. An action goal is a validated plan step, not raw actuation

- Action clients send a goal (e.g. a `PoseStamped` for navigation); the
  action server acknowledges, streams feedback, and returns a result.
  Rejected goals produce no result — the client must check `accepted`
  before waiting.
- Nav2's `NavigateToPose` / `FollowWaypoints` action servers take poses
  and a behaviour-tree override; `nav2_simple_commander` wraps them with
  `wait_for_server()`, goal construction, and `cancelTask()`.
  `ComputePathToPose` separates *path computation* (goal/start/viapoints,
  error codes such as `GOAL_OCCUPIED`, `NO_VALID_PATH`) from execution.

Source: https://github.com/ros-navigation/navigation2/blob/main/nav2_simple_commander/README.md
and https://github.com/ros-navigation/navigation2/blob/main/nav2_msgs/action/ComputePathToPose.action

- MoveIt 2 motion planning separates the *request* (start state, goal
  constraints, path constraints, allowed planning time) from the
  planner, and checks collisions by default. The planning interface is
  a ROS action or service offered by `move_group`; the Python API plans
  first (`plan()`), then executes the returned trajectory separately.

Source: https://github.com/moveit/moveit2_tutorials/blob/main/doc/concepts/motion_planning.rst
and https://github.com/moveit/moveit2_tutorials/blob/main/doc/examples/motion_planning_python_api/scripts/motion_planning_python_api_tutorial.py
(plan-and-execute helper: `plan()` then `execute()`).

This is the strongest primary-source evidence for the "plan vs.
command" separation in this batch: a planner produces a checked
trajectory/plan; execution is a distinct, separately-gated step.

### B3. Live state must be re-read at execution time

- Topics carry continuous robot state (sensor data, status); services
  return current configuration on demand. An agent that grounds a goal
  in a stale pose or stale sensor reading risks acting on a world that
  no longer exists.
- MoveIt planning accepts an explicit `start_state` override rather than
  assuming the current state; the caller is responsible for supplying
  it.

Source: ROS 2 Interfaces page (Topics / Services sections) and
`moveit_msgs/msg/MotionPlanRequest.msg`:
https://github.com/ros-planning/moveit_msgs/blob/master/msg/MotionPlanRequest.msg
(`start_state`, `goal_constraints`, `path_constraints`,
`allowed_planning_time`).

### B4. What primary sources do *not* provide

No official MCP specification, ROS 2 documentation page, Nav2 or MoveIt
documentation found in this batch defines an LLM-agent safety layer
(e.g. "the model must confirm before motion"). Safety in these sources
is structural: schema validation, action acceptance/rejection,
cancellation, collision checking, and host-level approval in MCP.
Any "LLM must confirm" rule for Pilot must be Pilot/Sage policy, not
borrowed from these sources. This gap is recorded rather than filled
with a blog or paper summary.

## C. MCP + tool calling for physical / industrial control: recurring patterns

Synthesis only — no single primary source combines MCP and robot
actuation; the patterns below are recombinations of A and B.

1. **Discovery before actuation.** List tools/resources first
   (`tools/list`, `resources/*`), then fill arguments from live
   responses. (A2, A3)
2. **Read-only state via resources/topics; write via gated tools.**
   Separate the context channel from the actuation channel. (A3, B1)
3. **Long-running actuation as actions, not services.** Goals get
   feedback and cancellation; rejected goals must be detected before
   awaiting a result. (B1, B2)
4. **Plan, then execute as two steps.** A planner returns a checked
   plan/trajectory; execution is a separate call that can be cancelled
   and re-validated. (B2)
5. **Human confirmation at the actuation boundary.** Elicitation
   (MCP) or an interrupt/approval (host) pauses before a destructive
   or physical call; the confirmed call carries the user's decision,
   not a re-derived model guess. (A4)
6. **Annotations and schemas are advisory.** `inputSchema` validation
   and `destructiveHint` help, but do not replace argument-level
   authorisation, fresh state reads, or a gate. (A5, B3)

## Implications for NereidPilot

- **Meta-tools catalogue.** Build the catalogue from live discovery
  (`tools/list`-style enumeration of Link/NereidAgent capabilities),
  not from a static LLM prompt. Each entry needs: name, JSON-Schema
  `inputSchema`, `outputSchema`, `readOnly` / `destructive` flags, and
  a "state resource" it depends on. Catalogue entries with no live
  backing must be dropped before planning.
- **Sage gate.** Sage is the actuation boundary: it must re-validate
  arguments against the *current* catalogue and re-read live state
  before approval, and treat `destructiveHint` as a signal, never as
  proof of safety. Confirmation should be elicitation-style: show the
  exact resolved arguments (device_id, pose, parameters) and require
  an explicit accept/decline; a retry with `inputResponses` must not
  silently re-derive arguments.
- **Link `command_task` dispatch.** Dispatch should be an *action*
  (goal/feedback/cancel/result), not a fire-and-forget service call:
  accept/reject must be surfaced, feedback streamed, and cancellation
  supported. A rejected `command_task` must not be retried as if it
  had succeeded.
- **Agent local re-evaluation.** The edge Agent must re-check the
  plan against live state and local constraints before every write —
  the same "plan vs. command" split as MoveIt `plan()` then
  `execute()`. Pilot approval does not substitute for edge
  re-evaluation; both gates are required.
- **Grounding rule.** Any `device_id`, pose, or parameter the model
  emits must originate from a fresh discovery/read in the same run.
  If it cannot be traced to such a read, the Plan is ungrounded and
  must be rejected by Sage before dispatch.
