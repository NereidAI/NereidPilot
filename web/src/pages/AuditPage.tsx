// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useQuery } from "@tanstack/react-query";
import { Card, Table } from "antd";
import { useTranslation } from "react-i18next";

import PageHeader from "../components/PageHeader";
import { fetchAudit } from "../api/client";

/** Audit trail, keyed by plan_id (contract §6). */
export default function AuditPage() {
  const { t } = useTranslation();
  const audit = useQuery({ queryKey: ["audit"], queryFn: fetchAudit });
  return (
    <>
      <PageHeader title={t("nav.audit")} helpId="audit" />
      <Card>
      <Table
        rowKey="plan_id"
        loading={audit.isLoading}
        dataSource={audit.data ?? []}
        columns={[
          { title: t("pages.audit.planId"), dataIndex: "plan_id" },
          { title: t("pages.audit.decision"), render: (r) => `${r.decision_id} v${r.decision_version}` },
          { title: t("pages.audit.device"), dataIndex: "device_id", render: (v) => v ?? "—" },
          { title: t("pages.audit.result"), dataIndex: "result" },
          { title: t("pages.audit.timestamp"), dataIndex: "timestamp" },
        ]}
      />
      </Card>
    </>
  );
}
