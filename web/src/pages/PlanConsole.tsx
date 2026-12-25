// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Button, Card, Col, Form, Input, Row, Space, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";

import { createPlan, fetchAudit, fetchHealth, type PlanStep, type PlanResponse } from "../api/client";

const EXAMPLES = [
  "List devices in the warehouse",
  "Show me the fleet",
  "Get device functions for the pump",
  "Invoke the pump",
];

const verdictColor = (r: string) =>
  r === "allow" ? "success" : r === "confirm_required" ? "warning" : "error";

/** Plan console: submit an intent, see the Plan, Sage verdict, and audit. */
export default function PlanConsole() {
  const [intent, setIntent] = useState(EXAMPLES[0]);
  const [token, setToken] = useState("");
  const [result, setResult] = useState<PlanResponse | null>(null);

  const health = useQuery({ queryKey: ["health"], queryFn: fetchHealth, retry: false });
  const audit = useQuery({ queryKey: ["audit"], queryFn: fetchAudit });
  const create = useMutation({
    mutationFn: () => createPlan(intent, token || null),
    onSuccess: (data) => {
      setResult(data);
      audit.refetch();
    },
  });

  const stepColumns: ColumnsType<PlanStep> = [
    { title: "Step", dataIndex: "step_id", key: "step_id" },
    { title: "Tool", dataIndex: "tool", key: "tool" },
    { title: "Args", render: (s) => JSON.stringify(s.args), key: "args" },
    {
      title: "Read-only",
      render: (s) => (s.read_only ? <Tag color="success">yes</Tag> : <Tag color="error">write</Tag>),
      key: "read_only",
    },
    {
      title: "Confirm",
      render: (s) => (s.confirmation_required ? <Tag>required</Tag> : "—"),
      key: "confirmation_required",
    },
  ];

  return (
    <>
      <Row gutter={16}>
        <Col span={12}>
          <Card title="New intent">
            <Form layout="vertical" onFinish={() => create.mutate()}>
              <Form.Item label="Intent">
                <Input.TextArea rows={3} value={intent} onChange={(e) => setIntent(e.target.value)} />
              </Form.Item>
              <Form.Item label="Confirmation token (write steps only)">
                <Input value={token} onChange={(e) => setToken(e.target.value)} />
              </Form.Item>
              <Space>
                <Button type="primary" htmlType="submit" loading={create.isPending}>
                  Create Plan
                </Button>
                {EXAMPLES.map((ex) => (
                  <Button key={ex} onClick={() => setIntent(ex)}>
                    {ex}
                  </Button>
                ))}
              </Space>
            </Form>
          </Card>
        </Col>
        <Col span={12}>
          <Card
            title="Backend"
            extra={<Tag color={health.isSuccess ? "success" : "error"}>{health.isSuccess ? "online" : "offline"}</Tag>}
          >
            <Typography.Text type="secondary">
              API on :8000 (proxied). Only Sage <Tag color="success">allow</Tag> Plans are
              dispatched via Link command_task.
            </Typography.Text>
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
              <Tag>{result.dispatched ? `dispatched: ${result.dispatch_status}` : "held"}</Tag>
            </Space>
          }
        >
          <Table rowKey="step_id" dataSource={result.plan.steps} columns={stepColumns} pagination={false} />
          <Typography.Paragraph style={{ marginTop: 12 }} type="secondary">
            Decision {result.plan.sage_evaluation.decision_id} v
            {result.plan.sage_evaluation.version} · max_steps {result.plan.constraints.max_steps} ·
            local_model_only {String(result.plan.constraints.local_model_only)}
          </Typography.Paragraph>
        </Card>
      )}

      <Typography.Text type="secondary">
        Full trail under the Audit menu item.
      </Typography.Text>
    </>
  );
}
