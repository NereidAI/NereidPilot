// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { Drawer } from "antd";
import { useTranslation } from "react-i18next";
import { Markdown } from "./Markdown";

import { useHelpStore } from "../help/helpStore";

/** Global help drawer: renders the selected document on the right. */
export default function HelpDrawer() {
  const { t } = useTranslation();
  const docId = useHelpStore((s) => s.docId);
  const close = useHelpStore((s) => s.close);
  return (
    <Drawer
      title={docId ? t(`helpDocs.${docId}.title`) : ""}
      placement="right"
      width={480}
      open={docId !== null}
      onClose={close}
      destroyOnClose
    >
      {docId && <Markdown>{t(`helpDocs.${docId}.body`)}</Markdown>}
    </Drawer>
  );
}
