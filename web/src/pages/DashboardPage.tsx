// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useQuery } from "@tanstack/react-query";
import { Card, Col, Row, Statistic, Table } from "antd";

import { fetchAudit, fetchDashboard, fetchHealth } from "../api/client";

/** Overview: plan totals, Sage verdict breakdown, recent audit. */
export default function DashboardPage() {
  const health = useQuery({ queryKey: ["health"], queryFn: fetchHealth, retry: false });
  const stats = useQuery({ queryKey: ["dashboard"], queryFn: fetchDashboard });
  const audit = useQuery({ queryKey: ["audit"], queryFn: fetchAudit });

  return (
    <>
      <Row gutter={16}>
        <Col span={6}>
          <Card>
            <Statistic title="Plans" value={stats.data?.total_plans ?? 0} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="Dispatched" value={stats.data?.dispatched ?? 0} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="Audit records" value={stats.data?.audit_records ?? 0} />
          </Card>
        </Col>
        <Col span={6}>
          <Card>
            <Statistic title="Backend" value={health.isSuccess ? health.data.status : "offline"} />
          </Card>
        </Col>
      </Row>
      <Card title="Sage verdicts" style={{ marginTop: 16 }}>
        {Object.entries(stats.data?.verdicts ?? {}).map(([k, v]) => (
          <span key={k} style={{ marginRight: 16 }}>
            {k}: <strong>{v}</strong>
          </span>
        ))}
      </Card>
      <Card title="Recent audit" style={{ marginTop: 16 }}>
        <Table
          rowKey="plan_id"
          loading={audit.isLoading}
          dataSource={(audit.data ?? []).slice(0, 10)}
          columns={[
            { title: "Plan ID", dataIndex: "plan_id" },
            { title: "Decision", render: (r) => `${r.decision_id} v${r.decision_version}` },
            { title: "Result", dataIndex: "result" },
            { title: "Timestamp", dataIndex: "timestamp" },
          ]}
        />
      </Card>
    </>
  );
}
