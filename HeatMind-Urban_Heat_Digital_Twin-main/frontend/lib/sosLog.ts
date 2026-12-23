"use client";

export interface SosLogEntry {
  at: string;
  kind: "sos_open" | "checkin_ok" | "checkin_escalated" | "need_help";
  persona: string;
  note?: string;
}

const KEY = "heatmind-sos-log";

export function logSosEvent(entry: Omit<SosLogEntry, "at"> & { at?: string }) {
  if (typeof window === "undefined") return;
  try {
    const cur = readSosLog();
    const next: SosLogEntry = { at: entry.at ?? new Date().toISOString(), kind: entry.kind, persona: entry.persona, note: entry.note };
    localStorage.setItem(KEY, JSON.stringify([next, ...cur].slice(0, 50)));
  } catch {
    /* ignore storage errors */
  }
}

export function readSosLog(): SosLogEntry[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = localStorage.getItem(KEY);
    if (!raw) return [];
    const arr = JSON.parse(raw);
    return Array.isArray(arr) ? arr : [];
  } catch {
    return [];
  }
}
