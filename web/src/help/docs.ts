// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

// Help document catalog: id -> title + Markdown body. The Help Center
// renders these; PageHeader help buttons deep-link by id.

export interface HelpDoc {
  id: string;
  title: string;
  body: string;
}

export const HELP_DOCS: HelpDoc[] = [
  {
    id: "plan-console",
    title: "Plan Console",
    body: `# Plan Console

Submit an intent and Pilot drafts a Plan: ordered steps over the
meta-tool catalogue, with \`read_only\` taken from the catalogue, never
from the model.

Only Plans whose NereidSage verdict is **allow** are dispatched, via
NereidLink \`command_task\`. Write steps (invoke_device) always require
confirmation and are held until a human confirms.

## Try it
- "List devices" — read-only, dispatched.
- "Invoke the pump" — write, held as confirm_required.`,
  },
  {
    id: "audit",
    title: "Audit",
    body: `# Audit

Every invocation is recorded by \`plan_id\`: Sage decision id and
version, device, confirmation-token presence, result, and timestamp.
The same fields are recorded on the edge by NereidAgent, so Horizon
can trace the full chain by \`plan_id\`.

Storage is PostgreSQL (\`plans\` + \`audit_records\`), provisioned by
migration, never auto-created at startup.`,
  },
  {
    id: "sso",
    title: "SSO / Single Sign-On",
    body: `# SSO (NereidSphere ticket, mode 1)

NereidSphere is the only component that speaks OIDC to NereidIdentity.
Pilot trusts NS tickets:

1. Sign in -> NS \`/auth/enter/nereidpilot\` (OIDC login if needed).
2. NS mints a single-use, 30-second, audience-bound ticket.
3. Pilot verifies it server-to-server, JIT-provisions a local user,
   and sets a signed product session cookie.

Pilot never trusts browser-supplied identity headers. Local mode
(\`SSO_MODE=local\`) is the dev break-glass only.`,
  },
];
