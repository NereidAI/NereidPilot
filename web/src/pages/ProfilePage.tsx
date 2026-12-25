// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Button, Card, Descriptions, Form, Input, Tag } from "antd";
import { useTranslation } from "react-i18next";

import PageHeader from "../components/PageHeader";
import { updateProfile } from "../api/client";
import { useAuth } from "../store/auth";

/** Current identity; name/username editable and persisted in PostgreSQL. */
export default function ProfilePage() {
  const { me, load } = useAuth();
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const [username, setUsername] = useState("");

  useEffect(() => {
    if (!me) void load();
    else {
      setName(me.name ?? "");
      setUsername(me.preferred_username ?? "");
    }
  }, [me, load]);

  const save = useMutation({
    mutationFn: () => updateProfile({ name, preferred_username: username }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["auth"] }),
  });

  if (!me) return null;
  return (
    <>
      <PageHeader title={t("nav.profile")} helpId="sso" />
      <Card>
        <Descriptions column={1}>
          <Descriptions.Item label={t("pages.profile.subject")}>{me.sub}</Descriptions.Item>
          <Descriptions.Item label={t("pages.profile.email")}>{me.email ?? "—"}</Descriptions.Item>
          <Descriptions.Item label={t("pages.profile.roles")}>
            {me.roles.map((r) => (
              <Tag key={r}>{r}</Tag>
            ))}
          </Descriptions.Item>
          <Descriptions.Item label={t("pages.profile.authMode")}>{me.mode}</Descriptions.Item>
        </Descriptions>
        <Form layout="vertical" style={{ marginTop: 16 }}>
          <Form.Item label={t("pages.profile.name")}>
            <Input value={name} onChange={(e) => setName(e.target.value)} />
          </Form.Item>
          <Form.Item label={t("pages.profile.username")}>
            <Input value={username} onChange={(e) => setUsername(e.target.value)} />
          </Form.Item>
          <Button type="primary" loading={save.isPending} onClick={() => save.mutate()}>
            {t("pages.profile.save")}
          </Button>
        </Form>
      </Card>
    </>
  );
}
