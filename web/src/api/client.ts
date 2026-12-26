// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import axios from "axios";

/** Shared HTTP client for the Pilot API (proxied to :8000 in dev). */
export const api = axios.create({ baseURL: "/api" });

export interface PlanStep {
  step_id: string;
  tool: string;
  args: Record<string, unknown>;
  read_only: boolean;
  confirmation_required: boolean;
}

export interface Plan {
  plan_id: string;
  schema_version: number;
  issued_by: string;
  sage_evaluation: {
    decision_id: string;
    version: number;
    result: "allow" | "deny" | "confirm_required";
    trace_ref: string;
  };
  steps: PlanStep[];
  constraints: { max_steps: number; deadline: string; local_model_only: boolean };
  model?: { predictor_id: string; endpoint_class: string } | null;
}

export interface PlanResponse {
  plan: Plan;
  dispatched: boolean;
  dispatch_status: string | null;
}

export interface AuditRecord {
  plan_id: string;
  decision_id: string;
  decision_version: number;
  device_id: string | null;
  confirmation_token_present: boolean;
  result: string;
  timestamp: string;
}

/** Create a Plan from an intent; Sage gate + dispatch happen server-side. */
export async function createPlan(
  intent: string,
  confirmationToken?: string | null,
): Promise<PlanResponse> {
  const { data } = await api.post<PlanResponse>("/plans", {
    intent,
    confirmation_token: confirmationToken || null,
  });
  return data;
}

/** Fetch audit records, newest first. */
export async function fetchAudit(): Promise<AuditRecord[]> {
  const { data } = await api.get<AuditRecord[]>("/audit");
  return data;
}

export interface PlanDetail {
  plan: Record<string, unknown>;
  intent: string;
  sage_result: string;
  dispatched: boolean;
  audit: AuditRecord | null;
}

/** Fetch one Plan's full detail plus its audit record, by plan_id. */
export async function fetchPlanDetail(planId: string): Promise<PlanDetail> {
  const { data } = await api.get<PlanDetail>(`/plans/${encodeURIComponent(planId)}`);
  return data;
}

/** Liveness probe. */
export async function fetchHealth(): Promise<{ status: string }> {
  const { data } = await api.get<{ status: string }>("/health");
  return data;
}

export interface DashboardStats {
  total_plans: number;
  dispatched: number;
  audit_records: number;
  verdicts: Record<string, number>;
}

/** Dashboard aggregates (plan totals, verdict breakdown). */
export async function fetchDashboard(): Promise<DashboardStats> {
  const { data } = await api.get<DashboardStats>("/dashboard");
  return data;
}

export interface MeResponse {
  sub: string;
  email: string | null;
  name: string | null;
  preferred_username: string | null;
  roles: string[];
  mode: string;
}

/** Current session identity; throws on 401 (unauthenticated). */
export async function fetchMe(): Promise<MeResponse> {
  const { data } = await api.get<MeResponse>("/auth/me");
  return data;
}

/** Persisted user settings. */
export async function fetchSettings(): Promise<Record<string, unknown>> {
  const { data } = await api.get<Record<string, unknown>>("/settings");
  return data;
}

/** Save user settings (language, UI preferences). */
export async function saveSettings(settings: Record<string, unknown>): Promise<Record<string, unknown>> {
  const { data } = await api.put<Record<string, unknown>>("/settings", settings);
  return data;
}

/** Test a predictor endpoint (OpenAI-compatible chat ping). */
export async function testPredictor(input: {
  base_url: string;
  model: string;
  protocol?: string;
  api_key?: string | null;
  timeout_seconds?: number;
}): Promise<{ ok: boolean; model: string; latency_ms: number; error?: string }> {
  const { data } = await api.post("/predictors/test", input);
  return data;
}

/** Edit local user name/username. */
export async function updateProfile(update: {
  name?: string | null;
  preferred_username?: string | null;
}): Promise<unknown> {
  const { data } = await api.patch("/profile", update);
  return data;
}
