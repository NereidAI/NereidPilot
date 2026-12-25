// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useState } from "react";
import { Button, Card, Col, Row, Typography } from "antd";
import { SafetyOutlined } from "@ant-design/icons";
import { useTranslation } from "react-i18next";

import { useAuth } from "../store/auth";

/** Login entry: SSO via NereidSphere (mode 1) or local break-glass. */
export default function LoginPage() {
  const { me } = useAuth();
  const [busy, setBusy] = useState(false);
  const { t } = useTranslation();

  return (
    <Row justify="center" style={{ paddingTop: 96 }}>
      <Col span={8}>
        <Card>
          <Typography.Title level={3}>{t("pages.login.title")}</Typography.Title>
          <Typography.Paragraph type="secondary">{t("pages.login.body")}</Typography.Paragraph>
          {me ? (
            <Typography.Paragraph>
              {me.preferred_username ?? me.name} ({me.mode}).
            </Typography.Paragraph>
          ) : null}
          <Button
            type="primary"
            icon={<SafetyOutlined />}
            loading={busy}
            onClick={() => {
              setBusy(true);
              window.location.href = "/api/auth/login";
            }}
          >
            {t("pages.login.button")}
          </Button>
        </Card>
      </Col>
    </Row>
  );
}
