// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

import { create } from "zustand";

/** Global help-drawer state: which document is open (null = closed). */
interface HelpState {
  docId: string | null;
  open: (docId: string) => void;
  close: () => void;
}

export const useHelpStore = create<HelpState>((set) => ({
  docId: null,
  open: (docId) => set({ docId }),
  close: () => set({ docId: null }),
}));
