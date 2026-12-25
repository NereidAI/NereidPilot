// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useState } from "react";
import { Button, Card, Col, Row, Typography } from "antd";
import { SafetyOutlined } from "@ant-design/icons";

import { useAuth } from "../store/auth";

/** Login entry: SSO via NereidSphere (mode 1) or local break-glass. */
export default function LoginPage() {
  const { me } = useAuth();
  const [busy, setBusy] = useState(false);

  return (
    <Row justify="center" style={{ paddingTop: 96 }}>
      <Col span={8}>
        <Card>
          <Typography.Title level={3}>Sign in to NereidPilot</Typography.Title>
          <Typography.Paragraph type="secondary">
            NereidSphere is the only login surface for the suite. Pilot
            exchanges a single-use NS ticket for a local session.
          </Typography.Paragraph>
          {me ? (
            <Typography.Paragraph>
              Signed in as {me.preferred_username ?? me.name} ({me.mode} mode).
            </Typography.Paragraph>
          ) : null}
          <Button
            type="primary"
            icon={<SafetyOutlined />}
            loading={busy}
            onClick={() => {
              setBusy(true);
              window.location.href = "/auth/login";
            }}
          >
            Sign in with NereidSphere
          </Button>
        </Card>
      </Col>
    </Row>
  );
}
