// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

// footerVersion normalizes the build-time VITE_APP_VERSION stamp for the
// sidebar footer (same contract as NereidLink/web).
export function footerVersion(raw: string | undefined): string {
  const stamped = raw?.trim();
  return stamped ? stamped : "dev";
}
