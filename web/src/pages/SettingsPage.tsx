// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button, Card, Descriptions, Form, Select, Space } from "antd";
import { useTranslation } from "react-i18next";

import PageHeader from "../components/PageHeader";
import { fetchHealth, fetchSettings, saveSettings } from "../api/client";
import { useAuth } from "../store/auth";

/** User settings: language preference persisted in PostgreSQL. */
export default function SettingsPage() {
  const { me } = useAuth();
  const { t, i18n } = useTranslation();
  const queryClient = useQueryClient();
  const [language, setLanguage] = useState(i18n.language?.startsWith("zh") ? "zh" : "en");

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
  }, [settings.data]);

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
    </>
  );
}
