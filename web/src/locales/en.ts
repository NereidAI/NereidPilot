// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

// English UI strings (default language).
export default {
  nav: {
    dashboard: "Dashboard",
    plans: "Plan Console",
    audit: "Audit",
    profile: "Profile",
    settings: "Settings",
    help: "Help",
    signOut: "Sign out",
    signIn: "Sign in",
  },
  common: {
    version: "Version",
    search: "Search",
    backend: "Backend",
    online: "online",
    offline: "offline",
    yes: "yes",
    no: "no",
    required: "required",
    held: "held",
    unreachable: "unreachable",
    expand: "Expand",
    collapse: "Collapse",
  },
  pages: {
    dashboard: {
      plans: "Plans",
      dispatched: "Dispatched",
      auditRecords: "Audit records",
      verdicts: "Sage verdicts",
      recentAudit: "Recent audit",
    },
    login: {
      title: "Sign in to NereidPilot",
      body:
        "NereidSphere is the only login surface for the suite. Pilot exchanges a single-use NS ticket for a local session.",
      button: "Sign in with NereidSphere",
    },
    profile: {
      subject: "Subject (sub)",
      username: "Username",
      name: "Name",
      email: "Email",
      roles: "Roles",
      authMode: "Auth mode",
      save: "Save profile",
    },
    settings: {
      authMode: "Auth mode",
      backend: "Backend",
      version: "Version",
      sso: "SSO",
      ssoBody:
        "Mode 1 (NS ticket). Configure via SSO_MODE / NS_BASE_URL / NS_CLIENT_SECRET on the backend.",
      language: "Language",
      save: "Save",
      predictor: "LLM Predictor (OpenAI-compatible)",
      baseUrl: "Base URL",
      model: "Model",
      apiKey: "API key",
      timeout: "Timeout (seconds)",
      maxSteps: "Max steps",
      savePredictor: "Save predictor",
      testConnection: "Test connection",
      testOk: "OK",
      testFail: "Failed",
    },
    help: {
      searchPlaceholder: "Search help…",
      noMatch: "No matching help",
    },
    planConsole: {
      newIntent: "New intent",
      intent: "Intent",
      token: "Confirmation token (write steps only)",
      create: "Create Plan",
      backend: "Backend",
      backendBody:
        "API on :8000 (proxied). Only Sage allow Plans are dispatched via Link command_task.",
      step: "Step",
      tool: "Tool",
      args: "Args",
      readOnly: "Read-only",
      confirm: "Confirm",
      write: "write",
      auditHint: "Full trail under the Audit menu item.",
      examples: "Examples (click to fill):",
      confirmResubmit: "Confirm & resubmit",
      history: "Recent plans (click a row for full Plan JSON)",
    },
    audit: {
      planId: "Plan ID",
      decision: "Decision",
      device: "Device",
      result: "Result",
      timestamp: "Timestamp",
      intent: "Intent",
      sageResult: "Sage verdict",
      dispatched: "Dispatched",
      steps: "Steps",
      planJson: "Plan JSON",
    },
  },
  helpDocs: {
    dashboard: {
      title: "Dashboard",
      body: `# Dashboard

Overview counts from PostgreSQL: total Plans, dispatched Plans,
audit records, and the Sage verdict breakdown. Recent audit rows
show the latest activity by plan_id.

The backend health indicator reflects GET /health on :8000.`,
    },
    "plan-console": {
      title: "Plan Console",
      body: `# Plan Console

Submit an intent and Pilot drafts a Plan: ordered steps over the
meta-tool catalogue, with read_only taken from the catalogue, never
from the model.

Only Plans whose NereidSage verdict is allow are dispatched, via
NereidLink command_task. Write steps (invoke_device) always require
confirmation and are held until a human confirms.

## Try it
- "List devices" — read-only, dispatched.
- "Invoke the pump" — write, held as confirm_required.`,
    },
    audit: {
      title: "Audit",
      body: `# Audit

Every invocation is recorded by plan_id: Sage decision id and
version, device, confirmation-token presence, result, and timestamp.
The same fields are recorded on the edge by NereidAgent, so Horizon
can trace the full chain by plan_id.

Storage is PostgreSQL (plans + audit_records), provisioned by
migration, never auto-created at startup.`,
    },
    sso: {
      title: "SSO / Single Sign-On",
      body: `# SSO (NereidSphere ticket, mode 1)

NereidSphere is the only component that speaks OIDC to NereidIdentity.
Pilot trusts NS tickets:

1. Sign in -> NS /auth/enter/nereidpilot (OIDC login if needed).
2. NS mints a single-use, 30-second, audience-bound ticket.
3. Pilot verifies it server-to-server, JIT-provisions a local user,
   and sets a signed product session cookie.

Pilot never trusts browser-supplied identity headers. Local mode
(SSO_MODE=local) is the dev break-glass only.`,
    },
  },
};
