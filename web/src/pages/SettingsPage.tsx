// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useQuery } from "@tanstack/react-query";
import { Card, Descriptions } from "antd";

import { fetchHealth } from "../api/client";
import { useAuth } from "../store/auth";

/** Read-only deployment settings: auth mode, backend health, version. */
export default function SettingsPage() {
  const { me } = useAuth();
  const health = useQuery({ queryKey: ["health"], queryFn: fetchHealth, retry: false });

  return (
    <Card title="Settings">
      <Descriptions column={1}>
        <Descriptions.Item label="Auth mode">{me?.mode ?? "—"}</Descriptions.Item>
        <Descriptions.Item label="Backend">
          {health.isSuccess ? `${health.data.status} (:8000)` : "unreachable"}
        </Descriptions.Item>
        <Descriptions.Item label="Version">
          {import.meta.env.VITE_APP_VERSION ?? "dev"}
        </Descriptions.Item>
        <Descriptions.Item label="SSO">
          Mode 1 (NS ticket). Configure via SSO_MODE / NS_BASE_URL /
          NS_CLIENT_SECRET on the backend.
        </Descriptions.Item>
      </Descriptions>
    </Card>
  );
}
