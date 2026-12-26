// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

// AppLayout implements the fixed application chrome shared with the
// sibling products: a collapsible Sider (256/80) with a data-driven
// menu and version footer, a sticky Header (collapse button,
// breadcrumb, help button, user menu), and the padded Content area.

import { useEffect, useState } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  Avatar,
  Breadcrumb,
  Button,
  Dropdown,
  Layout as AntLayout,
  Menu,
  Select,
  Space,
  Tooltip,
  Typography,
} from "antd";
import {
  FileTextOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  QuestionCircleOutlined,
  SettingOutlined,
  ThunderboltOutlined,
  UserOutlined,
} from "@ant-design/icons";
import { useTranslation } from "react-i18next";

import HelpDrawer from "./HelpDrawer";
import { useAuth } from "../store/auth";
import { footerVersion } from "../utils/version";

const { Sider, Header, Content } = AntLayout;

const SIDER_WIDTH = 256;
const SIDER_COLLAPSED_WIDTH = 80;

const languageOptions = [
  { value: "en", label: "English" },
  { value: "zh", label: "中文" },
];

export default function AppLayout() {
  const [collapsed, setCollapsed] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const { me, load } = useAuth();
  const { t, i18n } = useTranslation();

  useEffect(() => {
    void load();
  }, [load]);

  const menuItems = [
    { key: "/", icon: <ThunderboltOutlined />, label: t("nav.dashboard") },
    { key: "/plans", icon: <ThunderboltOutlined />, label: t("nav.plans") },
    { key: "/audit", icon: <FileTextOutlined />, label: t("nav.audit") },
    { key: "/profile", icon: <UserOutlined />, label: t("nav.profile") },
    { key: "/settings", icon: <SettingOutlined />, label: t("nav.settings") },
    { key: "/help", icon: <QuestionCircleOutlined />, label: t("nav.help") },
  ];

  const titleKey: Record<string, string> = {
    "/": "nav.dashboard",
    "/dashboard": "nav.dashboard",
    "/plans": "nav.plans",
    "/audit": "nav.audit",
    "/profile": "nav.profile",
    "/settings": "nav.settings",
    "/help": "nav.help",
  };

  return (
    <AntLayout style={{ minHeight: "100vh" }}>
      <Sider
        width={SIDER_WIDTH}
        collapsedWidth={SIDER_COLLAPSED_WIDTH}
        collapsed={collapsed}
        style={{
          display: "flex",
          flexDirection: "column",
          height: "100vh",
          background: "#fff",
          position: "fixed",
          inset: 0,
          right: "auto",
          zIndex: 100,
          transition: "width 0.2s",
        }}
      >
        <div
          style={{
            height: 64,
            display: "flex",
            alignItems: "center",
            justifyContent: collapsed ? "center" : "flex-start",
            padding: "0 16px",
            borderBottom: "1px solid #f0f0f0",
          }}
        >
          <span style={{ fontSize: 18, fontWeight: 600, color: "#1677ff" }}>
            {collapsed ? "NP" : "NereidPilot"}
          </span>
        </div>
        <div style={{ flex: 1, overflowY: "auto", minHeight: 0 }}>
          <Menu
            mode="inline"
            theme="light"
            selectedKeys={[location.pathname]}
            inlineCollapsed={collapsed}
            items={menuItems}
            onClick={({ key }) => navigate(key)}
            style={{ borderRight: "none", marginTop: 8 }}
          />
        </div>
        <div
          style={{
            flex: "none",
            padding: "12px 16px",
            borderTop: "1px solid #f0f0f0",
            background: "#fff",
            fontSize: 12,
            textAlign: collapsed ? "center" : "left",
          }}
        >
          {!collapsed && <span>{t("common.version")}: </span>}
          <Typography.Text type="secondary" ellipsis>
            {footerVersion(import.meta.env.VITE_APP_VERSION)}
          </Typography.Text>
        </div>
      </Sider>

      <AntLayout
        style={{
          marginLeft: collapsed ? SIDER_COLLAPSED_WIDTH : SIDER_WIDTH,
          transition: "margin-left 0.2s",
        }}
      >
        <Header
          style={{
            padding: "0 24px",
            height: 64,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            background: "#fff",
            borderBottom: "1px solid #f0f0f0",
            position: "sticky",
            top: 0,
            zIndex: 50,
          }}
        >
          <Space size="middle">
            <Button
              type="text"
              icon={collapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
              onClick={() => setCollapsed(!collapsed)}
              aria-label={collapsed ? t("common.expand") : t("common.collapse")}
              style={{ fontSize: 16 }}
            />
            <Breadcrumb
              items={[
                { title: "NereidPilot" },
                { title: t(titleKey[location.pathname] ?? "nav.plans") },
              ]}
            />
          </Space>
          <Space size="middle">
            <Tooltip title={t("nav.help")}>
              <Button
                type="text"
                icon={<QuestionCircleOutlined />}
                onClick={() => navigate("/help")}
              />
            </Tooltip>
            <Select
              value={i18n.language?.startsWith("zh") ? "zh" : "en"}
              onChange={(value) => void i18n.changeLanguage(value)}
              options={languageOptions}
              size="small"
              style={{ width: 100 }}
            />
            <Dropdown
              menu={{
                items: [
                  { key: "/profile", label: t("nav.profile") },
                  { key: "/settings", label: t("nav.settings") },
                  { key: "signout", label: t("nav.signOut") },
                ],
                onClick: ({ key }) => {
                  if (key === "signout") window.location.href = "/api/auth/logout";
                  else navigate(key);
                },
              }}
              placement="bottomRight"
            >
              <Space style={{ cursor: "pointer" }}>
                <Avatar size="small" icon={<UserOutlined />} />
                <Typography.Text>{me?.preferred_username ?? me?.name ?? ""}</Typography.Text>
              </Space>
            </Dropdown>
          </Space>
        </Header>
        <Content style={{ padding: 24, background: "#f5f5f5" }}>
          <Outlet />
        </Content>
        <HelpDrawer />
      </AntLayout>
    </AntLayout>
  );
}
