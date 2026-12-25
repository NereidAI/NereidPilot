// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useMemo, useState } from "react";
import { Card, Empty, Input, List, Typography } from "antd";

import { HELP_DOCS } from "../help/docs";

/** Help center: searchable document list with Markdown rendering. */
export default function HelpCenterPage() {
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const docs = useMemo(
    () =>
      HELP_DOCS.filter(
        (d) =>
          !query ||
          d.title.toLowerCase().includes(query.toLowerCase()) ||
          d.body.toLowerCase().includes(query.toLowerCase()),
      ),
    [query],
  );

  return (
    <Card title="Help Center">
      <Input.Search
        placeholder="Search help…"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        style={{ marginBottom: 16 }}
      />
      {selected ? (
        <div>
          <Typography.Title level={4}>{selected}</Typography.Title>
          <pre style={{ whiteSpace: "pre-wrap" }}>
            {HELP_DOCS.find((d) => d.id === selected)?.body}
          </pre>
        </div>
      ) : docs.length ? (
        <List
          dataSource={docs}
          renderItem={(d) => (
            <List.Item onClick={() => setSelected(d.id)}>
              <List.Item.Meta title={d.title} description={d.id} />
            </List.Item>
          )}
        />
      ) : (
        <Empty description="No matching help" />
      )}
    </Card>
  );
}
