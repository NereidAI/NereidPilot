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

import { useAuth } from "../store/auth";
import { footerVersion } from "../utils/version";

const { Sider, Header, Content } = AntLayout;

const SIDER_WIDTH = 256;
const SIDER_COLLAPSED_WIDTH = 80;

const MENU_ITEMS = [
  { key: "/dashboard", icon: <ThunderboltOutlined />, label: "Dashboard" },
  { key: "/", icon: <ThunderboltOutlined />, label: "Plan Console" },
  { key: "/audit", icon: <FileTextOutlined />, label: "Audit" },
  { key: "/profile", icon: <UserOutlined />, label: "Profile" },
  { key: "/settings", icon: <SettingOutlined />, label: "Settings" },
  { key: "/help", icon: <QuestionCircleOutlined />, label: "Help" },
];

const TITLES: Record<string, string> = {
  "/dashboard": "Dashboard",
  "/": "Plan Console",
  "/audit": "Audit",
  "/profile": "Profile",
  "/settings": "Settings",
  "/help": "Help Center",
};

export default function AppLayout() {
  const [collapsed, setCollapsed] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();
  const { me, load } = useAuth();

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <AntLayout style={{ minHeight: "100vh" }}>
      <Sider
        width={SIDER_WIDTH}
        collapsedWidth={SIDER_COLLAPSED_WIDTH}
        collapsed={collapsed}
        style={{ display: "flex", flexDirection: "column", height: "100vh", background: "#fff" }}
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
            items={MENU_ITEMS}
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
          {!collapsed && <span>Version: </span>}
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
              aria-label={collapsed ? "Expand" : "Collapse"}
              style={{ fontSize: 16 }}
            />
            <Breadcrumb
              items={[
                { title: "NereidPilot" },
                { title: TITLES[location.pathname] ?? location.pathname },
              ]}
            />
          </Space>
          <Space size="middle">
            <Tooltip title="Help">
              <Button type="text" icon={<QuestionCircleOutlined />} onClick={() => navigate("/help")} />
            </Tooltip>
            <Dropdown
              menu={{
                items: [
                  { key: "/profile", label: "Profile" },
                  { key: "/settings", label: "Settings" },
                  { key: "signout", label: "Sign out" },
                ],
                onClick: ({ key }) => {
                  if (key === "signout") window.location.href = "/auth/logout";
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
      </AntLayout>
    </AntLayout>
  );
}
