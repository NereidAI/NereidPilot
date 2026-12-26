// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { Routes, Route } from "react-router-dom";

import AppLayout from "./components/AppLayout";
import RequireAuth from "./components/RequireAuth";
import DashboardPage from "./pages/DashboardPage";
import PlanConsole from "./pages/PlanConsole";
import AuditPage from "./pages/AuditPage";
import HelpCenterPage from "./pages/HelpCenterPage";
import LoginPage from "./pages/LoginPage";
import ProfilePage from "./pages/ProfilePage";
import SettingsPage from "./pages/SettingsPage";

/** Route table: layout shell wraps all product pages. */
export default function App() {
  return (
    <Routes>
      <Route
        element={
          <RequireAuth>
            <AppLayout />
          </RequireAuth>
        }
      >
        <Route path="/" element={<DashboardPage />} />
        <Route path="/dashboard" element={<DashboardPage />} />
        <Route path="/plans" element={<PlanConsole />} />
        <Route path="/audit" element={<AuditPage />} />
        <Route path="/profile" element={<ProfilePage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/help" element={<HelpCenterPage />} />
      </Route>
      <Route path="/auth/login" element={<LoginPage />} />
    </Routes>
  );
}
