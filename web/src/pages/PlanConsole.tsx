// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, Col, Collapse, Form, Input, Row, Space, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useTranslation } from "react-i18next";

import PageHeader from "../components/PageHeader";
import {
  createPlan,
  fetchAudit,
  fetchHealth,
  fetchPlanDetail,
  type PlanStep,
  type PlanResponse,
} from "../api/client";

const EXAMPLES_EN = [
  "List devices in the warehouse",
  "Show me the fleet",
  "Get device functions for the pump",
  "Invoke the pump",
];
const EXAMPLES_ZH = [
  "列出仓库里的设备",
  "显示舰队概况",
  "查询水泵的设备功能",
  "调用水泵",
];

const verdictColor = (r: string) =>
  r === "allow" ? "success" : r === "confirm_required" ? "warning" : "error";

/** Plan console: submit an intent, see the Plan, Sage verdict, and audit. */
export default function PlanConsole() {
  const { t, i18n } = useTranslation();
  const examples = i18n.language?.startsWith("zh") ? EXAMPLES_ZH : EXAMPLES_EN;
  const [intent, setIntent] = useState(EXAMPLES_EN[0]);
  const [token, setToken] = useState("");
  const [result, setResult] = useState<PlanResponse | null>(null);
  const [historyPlan, setHistoryPlan] = useState<string | null>(null);

  const queryClient = useQueryClient();
  const health = useQuery({ queryKey: ["health"], queryFn: fetchHealth, retry: false });
  const history = useQuery({ queryKey: ["audit"], queryFn: fetchAudit });
  const historyDetail = useQuery({
    queryKey: ["plan-detail", historyPlan],
    queryFn: () => fetchPlanDetail(historyPlan ?? ""),
    enabled: historyPlan !== null,
  });
  const create = useMutation({
    mutationFn: () => createPlan(intent, token || null),
    onSuccess: (data) => {
      setResult(data);
      void queryClient.invalidateQueries({ queryKey: ["audit"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
  const confirmResubmit = useMutation({
    mutationFn: () => createPlan(intent, `confirmed-${Date.now()}`),
    onSuccess: (data) => {
      setResult(data);
      void queryClient.invalidateQueries({ queryKey: ["audit"] });
      void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });

  const stepColumns: ColumnsType<PlanStep> = [
    { title: t("pages.planConsole.step"), dataIndex: "step_id", key: "step_id" },
    { title: t("pages.planConsole.tool"), dataIndex: "tool", key: "tool" },
    { title: t("pages.planConsole.args"), render: (s) => JSON.stringify(s.args), key: "args" },
    {
      title: t("pages.planConsole.readOnly"),
      render: (s) => (s.read_only ? <Tag color="success">{t("common.yes")}</Tag> : <Tag color="error">{t("pages.planConsole.write")}</Tag>),
      key: "read_only",
    },
    {
      title: t("pages.planConsole.confirm"),
      render: (s) => (s.confirmation_required ? <Tag>{t("common.required")}</Tag> : "—"),
      key: "confirmation_required",
    },
  ];

  return (
    <>
      <PageHeader title={t("nav.plans")} helpId="plan-console" />
      <Row gutter={16}>
        <Col span={12}>
          <Card title={t("pages.planConsole.newIntent")}>
            <Form layout="vertical" onFinish={() => create.mutate()}>
              <Form.Item label={t("pages.planConsole.intent")}>
                <Input.TextArea rows={3} value={intent} onChange={(e) => setIntent(e.target.value)} />
              </Form.Item>
              <Form.Item label={t("pages.planConsole.token")}>
                <Input value={token} onChange={(e) => setToken(e.target.value)} />
              </Form.Item>
              <Button type="primary" htmlType="submit" loading={create.isPending}>
                {t("pages.planConsole.create")}
              </Button>
              <div style={{ marginTop: 12 }}>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  {t("pages.planConsole.examples")}
                </Typography.Text>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 4 }}>
                  {examples.map((ex) => (
                    <Button key={ex} size="small" onClick={() => setIntent(ex)}>
                      {ex}
                    </Button>
                  ))}
                </div>
              </div>
            </Form>
          </Card>
        </Col>
        <Col span={12}>
          <Card
            title={t("pages.planConsole.backend")}
            extra={<Tag color={health.isSuccess ? "success" : "error"}>{health.isSuccess ? t("common.online") : t("common.offline")}</Tag>}
          >
            <Typography.Text type="secondary">{t("pages.planConsole.backendBody")}</Typography.Text>
          </Card>
        </Col>
      </Row>

      {result && (
        <Card
          title={`Plan ${result.plan.plan_id}`}
          style={{ marginTop: 16 }}
          extra={
            <Space>
              <Tag color={verdictColor(result.plan.sage_evaluation.result)}>
                {result.plan.sage_evaluation.result}
              </Tag>
              <Tag>{result.dispatched ? `dispatched: ${result.dispatch_status}` : t("common.held")}</Tag>
              {result.plan.sage_evaluation.result === "confirm_required" && !result.dispatched && (
                <Button
                  type="primary"
                  size="small"
                  loading={confirmResubmit.isPending}
                  onClick={() => confirmResubmit.mutate()}
                >
                  {t("pages.planConsole.confirmResubmit")}
                </Button>
              )}
            </Space>
          }
        >
          <Table rowKey="step_id" dataSource={result.plan.steps} columns={stepColumns} pagination={false} />
          <Typography.Paragraph style={{ marginTop: 12 }} type="secondary">
            {result.plan.sage_evaluation.decision_id} v{result.plan.sage_evaluation.version} ·
            max_steps {result.plan.constraints.max_steps} ·
            local_model_only {String(result.plan.constraints.local_model_only)}
            {result.plan.model && (
              <> · {result.plan.model.predictor_id} / {result.plan.model.endpoint_class}</>
            )}
          </Typography.Paragraph>
          <Collapse
            items={[
              {
                key: "json",
                label: t("pages.audit.planJson"),
                children: (
                  <pre style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
                    {JSON.stringify(result.plan, null, 2)}
                  </pre>
                ),
              },
            ]}
          />
        </Card>
      )}

      <Card title={t("pages.planConsole.history")} style={{ marginTop: 16 }}>
        <Table
          rowKey="plan_id"
          loading={history.isLoading}
          dataSource={history.data ?? []}
          onRow={(r) => ({ onClick: () => setHistoryPlan(r.plan_id), style: { cursor: "pointer" } })}
          columns={[
            { title: t("pages.audit.planId"), dataIndex: "plan_id" },
            { title: t("pages.audit.decision"), render: (r) => `${r.decision_id} v${r.decision_version}` },
            { title: t("pages.audit.device"), dataIndex: "device_id", render: (v) => v ?? "—" },
            { title: t("pages.audit.result"), dataIndex: "result" },
          ]}
        />
        {historyDetail.data && (
          <pre style={{ whiteSpace: "pre-wrap", wordBreak: "break-word" }}>
            {JSON.stringify(historyDetail.data.plan, null, 2)}
          </pre>
        )}
      </Card>

      <Typography.Text type="secondary">{t("pages.planConsole.auditHint")}</Typography.Text>
    </>
  );
}
