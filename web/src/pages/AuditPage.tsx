// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useQuery } from "@tanstack/react-query";
import { Card, Table } from "antd";

import { fetchAudit } from "../api/client";

/** Audit trail, keyed by plan_id (contract §6). */
export default function AuditPage() {
  const audit = useQuery({ queryKey: ["audit"], queryFn: fetchAudit });
  return (
    <Card title="Audit">
      <Table
        rowKey="plan_id"
        loading={audit.isLoading}
        dataSource={audit.data ?? []}
        columns={[
          { title: "Plan ID", dataIndex: "plan_id" },
          { title: "Decision", render: (r) => `${r.decision_id} v${r.decision_version}` },
          { title: "Device", dataIndex: "device_id", render: (v) => v ?? "—" },
          { title: "Result", dataIndex: "result" },
          { title: "Timestamp", dataIndex: "timestamp" },
        ]}
      />
    </Card>
  );
}
