// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { useEffect, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";

import { useAuth } from "../store/auth";

/** Guards protected routes: without a session, send the user to login. */
export default function RequireAuth({ children }: { children: ReactNode }) {
  const { me, load } = useAuth();
  const navigate = useNavigate();

  useEffect(() => {
    if (!me) void load();
  }, [me, load]);

  if (!me) {
    navigate("/auth/login", { replace: true });
    return null;
  }
  return <>{children}</>;
}
