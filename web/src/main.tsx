// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

// Bootstraps providers shared by the whole application: i18n, AntD
// (locale-bound), TanStack Query, and React Router.

import React from "react";
import ReactDOM from "react-dom/client";
import { App as AntdApp, ConfigProvider } from "antd";
import enUS from "antd/locale/en_US";
import zhCN from "antd/locale/zh_CN";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter } from "react-router-dom";
import { useTranslation } from "react-i18next";

import App from "./App";
import "./i18n";
import "./styles/global.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 30_000, retry: 1, refetchOnWindowFocus: false },
  },
});

// ThemedApp binds the reactive AntD locale to the i18n language.
function ThemedApp() {
  const { i18n } = useTranslation();
  const locale = i18n.language?.startsWith("zh") ? zhCN : enUS;
  return (
    <ConfigProvider locale={locale}>
      <AntdApp>
        <QueryClientProvider client={queryClient}>
          <BrowserRouter>
            <App />
          </BrowserRouter>
        </QueryClientProvider>
      </AntdApp>
    </ConfigProvider>
  );
}

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <ThemedApp />
  </React.StrictMode>,
);
