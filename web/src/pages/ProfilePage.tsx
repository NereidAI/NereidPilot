// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useEffect } from "react";
import { Card, Descriptions, Tag } from "antd";

import { useAuth } from "../store/auth";

/** Current identity as resolved by the backend session. */
export default function ProfilePage() {
  const { me, load } = useAuth();

  useEffect(() => {
    if (!me) void load();
  }, [me, load]);

  if (!me) return null;
  return (
    <Card title="Profile">
      <Descriptions column={1}>
        <Descriptions.Item label="Subject (sub)">{me.sub}</Descriptions.Item>
        <Descriptions.Item label="Username">{me.preferred_username ?? "—"}</Descriptions.Item>
        <Descriptions.Item label="Name">{me.name ?? "—"}</Descriptions.Item>
        <Descriptions.Item label="Email">{me.email ?? "—"}</Descriptions.Item>
        <Descriptions.Item label="Roles">
          {me.roles.map((r) => (
            <Tag key={r}>{r}</Tag>
          ))}
        </Descriptions.Item>
        <Descriptions.Item label="Auth mode">{me.mode}</Descriptions.Item>
      </Descriptions>
    </Card>
  );
}
