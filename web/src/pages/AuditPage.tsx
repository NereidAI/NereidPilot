// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Card, Descriptions, Drawer, Table } from "antd";
import { useTranslation } from "react-i18next";

import PageHeader from "../components/PageHeader";
import { fetchAudit, fetchPlanDetail, type AuditRecord } from "../api/client";
import { formatTimestamp } from "../utils/formatTime";

/** Audit trail, keyed by plan_id (contract §6). Click a row for full detail. */
export default function AuditPage() {
  const { t, i18n } = useTranslation();
  const audit = useQuery({ queryKey: ["audit"], queryFn: fetchAudit });
  const [selected, setSelected] = useState<string | null>(null);
  const detail = useQuery({
    queryKey: ["plan-detail", selected],
    queryFn: () => fetchPlanDetail(selected ?? ""),
    enabled: selected !== null,
  });

  return (
    <>
      <PageHeader title={t("nav.audit")} helpId="audit" />
      <Card>
        <Table
          rowKey="plan_id"
          loading={audit.isLoading}
          dataSource={audit.data ?? []}
          onRow={(record: AuditRecord) => ({
            onClick: () => setSelected(record.plan_id),
            style: { cursor: "pointer" },
          })}
          columns={[
            { title: t("pages.audit.planId"), dataIndex: "plan_id" },
            { title: t("pages.audit.decision"), render: (r) => `${r.decision_id} v${r.decision_version}` },
            { title: t("pages.audit.device"), dataIndex: "device_id", render: (v) => v ?? "—" },
            { title: t("pages.audit.result"), dataIndex: "result" },
            {
              title: t("pages.audit.timestamp"),
              dataIndex: "timestamp",
              render: (v: string) => formatTimestamp(v, i18n.language ?? "en"),
            },
          ]}
        />
      </Card>
      <Drawer
        title={selected ?? ""}
        width={640}
        open={selected !== null}
        onClose={() => setSelected(null)}
      >
        {detail.isLoading && <p>…</p>}
        {detail.data && (
          <>
            <Descriptions column={1} bordered>
              <Descriptions.Item label={t("pages.audit.intent")}>
                {String(detail.data.intent ?? "—")}
              </Descriptions.Item>
              <Descriptions.Item label={t("pages.audit.sageResult")}>
                {detail.data.sage_result}
              </Descriptions.Item>
              <Descriptions.Item label={t("pages.audit.dispatched")}>
                {detail.data.dispatched ? "yes" : "no"}
              </Descriptions.Item>
            </Descriptions>
            <h3>{t("pages.audit.steps")}</h3>
            <Table
              rowKey="step_id"
              pagination={false}
              dataSource={
                (detail.data.plan?.steps as Record<string, unknown>[] | undefined) ?? []
              }
              columns={[
                { title: "step_id", dataIndex: "step_id" },
                { title: "tool", dataIndex: "tool" },
                { title: "args", render: (r) => JSON.stringify(r.args ?? {}) },
                { title: "read_only", dataIndex: "read_only" },
                { title: "confirmation_required", dataIndex: "confirmation_required" },
              ]}
            />
            <h3>{t("pages.audit.planJson")}</h3>
            <pre style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
              {JSON.stringify(detail.data.plan, null, 2)}
            </pre>
          </>
        )}
      </Drawer>
    </>
  );
}
