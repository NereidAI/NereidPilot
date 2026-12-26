// Copyright (C) 2026 NereidAI
// SPDX-License-Identifier: Apache-2.0

/**
 * Locale-aware timestamp formatting:
 * - zh: YYYY/MM/DD HH:mm:ss (24-hour)
 * - en: MM/DD/YYYY hh:mm:ss AM/PM (12-hour)
 * Invalid input is returned unchanged.
 */
export function formatTimestamp(value: string, language: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (n: number) => String(n).padStart(2, "0");
  if (language.startsWith("zh")) {
    return (
      `${date.getFullYear()}/${pad(date.getMonth() + 1)}/${pad(date.getDate())} ` +
      `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
    );
  }
  const hours12 = date.getHours() % 12 || 12;
  return (
    `${pad(date.getMonth() + 1)}/${pad(date.getDate())}/${date.getFullYear()} ` +
    `${pad(hours12)}:${pad(date.getMinutes())}:${pad(date.getSeconds())} ` +
    `${date.getHours() < 12 ? "AM" : "PM"}`
  );
}
