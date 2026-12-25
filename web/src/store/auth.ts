// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { create } from "zustand";

import { fetchMe, type MeResponse } from "../api/client";

/** Session identity held in the UI; loaded from GET /auth/me. */
interface AuthState {
  me: MeResponse | null;
  load: () => Promise<void>;
}

export const useAuth = create<AuthState>((set) => ({
  me: null,
  load: async () => {
    try {
      set({ me: await fetchMe() });
    } catch {
      set({ me: null });
    }
  },
}));
