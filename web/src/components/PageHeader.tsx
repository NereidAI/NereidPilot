// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import type { ReactNode } from "react";
import { Button, Space, Tooltip, Typography } from "antd";
import { QuestionCircleOutlined } from "@ant-design/icons";
import { useTranslation } from "react-i18next";

import { useHelpStore } from "../help/helpStore";

interface PageHeaderProps {
  title: string;
  subtitle?: string;
  extra?: ReactNode;
  /** Help document id shown when the help button is pressed. */
  helpId?: string;
}

/** Standard page heading: title, subtitle, actions, and a help button. */
export default function PageHeader({ title, subtitle, extra, helpId }: PageHeaderProps) {
  const { t } = useTranslation();
  const open = useHelpStore((s) => s.open);
  return (
    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 16 }}>
      <div>
        <Typography.Title level={4} style={{ margin: 0 }}>
          {title}
        </Typography.Title>
        {subtitle && <Typography.Text type="secondary">{subtitle}</Typography.Text>}
      </div>
      <Space>
        {extra}
        {helpId && (
          <Tooltip title={t("nav.help")}>
            <Button type="text" icon={<QuestionCircleOutlined />} onClick={() => open(helpId)} />
          </Tooltip>
        )}
      </Space>
    </div>
  );
}
