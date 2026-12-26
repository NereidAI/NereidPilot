// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useQuery } from "@tanstack/react-query";
import { Card, Col, Row, Statistic, Table } from "antd";
import { useTranslation } from "react-i18next";

import PageHeader from "../components/PageHeader";
import { fetchAudit, fetchDashboard, fetchHealth } from "../api/client";
import { formatTimestamp } from "../utils/formatTime";

/** Overview: plan totals, Sage verdict breakdown, recent audit. */
export default function DashboardPage() {
  const { t, i18n } = useTranslation();
  const health = useQuery({ queryKey: ["health"], queryFn: fetchHealth, retry: false });
  const stats = useQuery({ queryKey: ["dashboard"], queryFn: fetchDashboard });
  const audit = useQuery({ queryKey: ["audit"], queryFn: fetchAudit });

  return (
    <>
      <PageHeader title={t("nav.dashboard")} helpId="dashboard" />
      <Row gutter={16}>
        <Col span={6}>
          <Card>
            <Statistic title={t("pages.dashboard.plans")} value={stats.data?.total_plans ?? 0} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title={t("pages.dashboard.dispatched")} value={stats.data?.dispatched ?? 0} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title={t("pages.dashboard.auditRecords")} value={stats.data?.audit_records ?? 0} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title={t("common.backend")} value={health.isSuccess ? health.data.status : "offline"} />
          </Card>
        </Col>
      </Row>
      <Card title={t("pages.dashboard.verdicts")} style={{ marginTop: 16 }}>
        {Object.entries(stats.data?.verdicts ?? {}).map(([k, v]) => (
          <span key={k} style={{ marginRight: 16 }}>
            {k}: <strong>{v}</strong>
          </span>
        ))}
      </Card>
      <Card title={t("pages.dashboard.recentAudit")} style={{ marginTop: 16 }}>
        <Table
          rowKey="plan_id"
          loading={audit.isLoading}
          dataSource={(audit.data ?? []).slice(0, 10)}
          columns={[
            { title: t("pages.audit.planId"), dataIndex: "plan_id" },
            { title: t("pages.audit.decision"), render: (r) => `${r.decision_id} v${r.decision_version}` },
            { title: t("pages.audit.result"), dataIndex: "result" },
            {
              title: t("pages.audit.timestamp"),
              dataIndex: "timestamp",
              render: (v: string) => formatTimestamp(v, i18n.language ?? "en"),
            },
          ]}
        />
      </Card>
    </>
  );
}
