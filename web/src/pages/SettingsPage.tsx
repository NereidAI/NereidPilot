// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, Descriptions, Form, Input, InputNumber, Select, Space } from "antd";
import { useTranslation } from "react-i18next";

import PageHeader from "../components/PageHeader";
import { fetchHealth, fetchSettings, saveSettings, testPredictor } from "../api/client";
import { useAuth } from "../store/auth";

/** User settings: language preference persisted in PostgreSQL. */
export default function SettingsPage() {
  const { me } = useAuth();
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [language, setLanguage] = useState(i18n.language?.startsWith("zh") ? "zh" : "en");
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [timeoutSeconds, setTimeoutSeconds] = useState(30);
  const [maxSteps, setMaxSteps] = useState(3);
  const [testResult, setTestResult] = useState<{ ok: boolean; latency_ms: number; error?: string } | null>(null);

  const health = useQuery({ queryKey: ["health"], queryFn: fetchHealth, retry: false });
  const settings = useQuery({ queryKey: ["settings"], queryFn: fetchSettings });
  const save = useMutation({
    mutationFn: () => saveSettings({ language }),
    onSuccess: () => {
      void i18n.changeLanguage(language);
      queryClient.invalidateQueries({ queryKey: ["settings"] });
    },
  });

  useEffect(() => {
    if (settings.data?.language) setLanguage(settings.data.language as string);
    const predictor = settings.data?.predictor as Record<string, unknown> | undefined;
    if (predictor) {
      setBaseUrl(String(predictor.base_url ?? ""));
      setModel(String(predictor.model ?? ""));
      setTimeoutSeconds(Number(predictor.timeout_seconds ?? 30));
      setMaxSteps(Number(predictor.max_steps ?? 3));
    }
  }, [settings.data]);

  const savePredictor = useMutation({
    mutationFn: () =>
      saveSettings({
        language,
        predictor: {
          base_url: baseUrl,
          model,
          api_key: apiKey,
          timeout_seconds: timeoutSeconds,
          max_steps: maxSteps,
        },
      }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["settings"] }),
  });

  const testConnection = useMutation({
    mutationFn: () =>
      testPredictor({
        base_url: baseUrl,
        model,
        protocol: "openai",
        api_key: apiKey || null,
        timeout_seconds: timeoutSeconds,
      }),
    onSuccess: (data) => setTestResult(data),
  });

  return (
    <>
      <PageHeader title={t("nav.settings")} helpId="sso" />
      <Card>
        <Descriptions column={1}>
          <Descriptions.Item label={t("pages.settings.authMode")}>{me?.mode ?? "—"}</Descriptions.Item>
          <Descriptions.Item label={t("pages.settings.backend")}>
            {health.isSuccess ? `${health.data.status} (:8000)` : t("common.unreachable")}
          </Descriptions.Item>
          <Descriptions.Item label={t("pages.settings.version")}>
            {import.meta.env.VITE_APP_VERSION ?? "dev"}
          </Descriptions.Item>
          <Descriptions.Item label={t("pages.settings.sso")}>
            {t("pages.settings.ssoBody")}
          </Descriptions.Item>
        </Descriptions>
        <Form layout="vertical" style={{ marginTop: 16 }}>
          <Form.Item label={t("pages.settings.language")}>
            <Space>
              <Select
                value={language}
                onChange={setLanguage}
                options={[
                  { value: "en", label: "English" },
                  { value: "zh", label: "中文" },
                ]}
                style={{ width: 160 }}
              />
              <Button type="primary" loading={save.isPending} onClick={() => save.mutate()}>
                {t("pages.settings.save")}
              </Button>
            </Space>
          </Form.Item>
        </Form>
      </Card>
      <Card title={t("pages.settings.predictor")} style={{ marginTop: 16 }}>
        <Form layout="vertical">
          <Form.Item label={t("pages.settings.baseUrl")}>
            <Input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="https://api.example.com/v1" />
          </Form.Item>
          <Form.Item label={t("pages.settings.model")}>
            <Input value={model} onChange={(e) => setModel(e.target.value)} placeholder="gpt-4o" />
          </Form.Item>
          <Form.Item label={t("pages.settings.apiKey")}>
            <Input.Password value={apiKey} onChange={(e) => setApiKey(e.target.value)} />
          </Form.Item>
          <Space>
            <Form.Item label={t("pages.settings.timeout")}>
              <InputNumber value={timeoutSeconds} onChange={(v) => setTimeoutSeconds(v ?? 30)} min={1} />
            </Form.Item>
            <Form.Item label={t("pages.settings.maxSteps")}>
              <InputNumber value={maxSteps} onChange={(v) => setMaxSteps(v ?? 3)} min={1} max={3} />
            </Form.Item>
          </Space>
          <Space>
            <Button type="primary" loading={savePredictor.isPending} onClick={() => savePredictor.mutate()}>
              {t("pages.settings.savePredictor")}
            </Button>
            <Button loading={testConnection.isPending} onClick={() => testConnection.mutate()}>
              {t("pages.settings.testConnection")}
            </Button>
            {testResult && (
              <span style={{ color: testResult.ok ? "#52c41a" : "#ff4d4f" }}>
                {testResult.ok
                  ? `${t("pages.settings.testOk")} (${testResult.latency_ms}ms)`
                  : `${t("pages.settings.testFail")}: ${testResult.error ?? ""}`}
              </span>
            )}
          </Space>
        </Form>
      </Card>
    </>
  );
}
