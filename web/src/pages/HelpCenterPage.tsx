// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useMemo, useState } from "react";
import { Card, Empty, Input, List, Typography } from "antd";
import { useTranslation } from "react-i18next";

import { Markdown } from "../components/Markdown";
import { HELP_IDS } from "../help/docs";

/** Help center: searchable, localized document list. */
export default function HelpCenterPage() {
  const { t } = useTranslation();
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string | null>(null);

  const docs = useMemo(
    () =>
      HELP_IDS.filter(
        (id) =>
          !query ||
          t(`helpDocs.${id}.title`)
            .toLowerCase()
            .includes(query.toLowerCase()) ||
          t(`helpDocs.${id}.body`)
            .toLowerCase()
            .includes(query.toLowerCase()),
      ),
    [query, t],
  );

  return (
    <Card title={t("nav.help")}>
      <Input.Search
        placeholder={t("pages.help.searchPlaceholder")}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        style={{ marginBottom: 16 }}
      />
      {selected ? (
        <div>
          <Typography.Title level={4}>{t(`helpDocs.${selected}.title`)}</Typography.Title>
          <Markdown>{t(`helpDocs.${selected}.body`)}</Markdown>
        </div>
      ) : docs.length ? (
        <List
          dataSource={docs as unknown as string[]}
          renderItem={(id) => (
            <List.Item onClick={() => setSelected(id)}>
              <List.Item.Meta title={t(`helpDocs.${id}.title`)} description={id} />
            </List.Item>
          )}
        />
      ) : (
        <Empty description={t("pages.help.noMatch")} />
      )}
    </Card>
  );
}
