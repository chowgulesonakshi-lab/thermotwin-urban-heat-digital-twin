"use client";

import { Bell, TriangleAlert, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { Persona } from "@/lib/api";
import { fmtTemp } from "@/lib/heatColorScale";
import { useFrames } from "@/lib/hooks";
import { TIMELINE, usePrefs } from "@/lib/store";

const VULN_SHIFT_C: Record<Persona, number> = {
  student: 0.0,
  worker: 1.5,
  senior: 3.0,
  cyclist: 0.5,
  gig_worker: 2.0,
};

function alertBand(adjustedC: number): { level: string; color: string } | null {
  if (adjustedC >= 54) return { level: "Emergency", color: "#dc2626" };
  if (adjustedC >= 41) return { level: "Danger", color: "#ef4444" };
  if (adjustedC >= 36) return { level: "Warning", color: "#fb8a1f" };
  if (adjustedC >= 32) return { level: "Caution", color: "#facc15" };
  return null;
}

/**
 * E4: Forecast-based heat alert with lead time from loaded prediction keyframes,
 * persona-adjusted using `vulnerability_shift_c`, plus optional Notification API prompt.
 */
export default function HeatAlertBanner() {
  const frames = useFrames((s) => s.frames);
  const persona = usePrefs((s) => s.persona);
  const units = usePrefs((s) => s.units);
  const [dismissedKey, setDismissedKey] = useState<string | null>(null);
  const [notifPerm, setNotifPerm] = useState<NotificationPermission | "unsupported">(() => {
    if (typeof window === "undefined" || !("Notification" in window)) return "unsupported";
    return Notification.permission;
  });
  const notifiedKey = useRef<string | null>(null);

  const alert = (() => {
    const shift = VULN_SHIFT_C[persona] ?? 0;
    for (let i = 0; i < frames.length; i++) {
      const f = frames[i];
      if (!f) continue;
      const feels = f.stats.street_mean_c;
      const band = alertBand(feels + shift);
      if (band) {
        const offsetMin = TIMELINE[i] ?? 0;
        return {
          key: `${persona}-${offsetMin}-${band.level}`,
          offsetMin,
          feelsC: feels,
          ...band,
        };
      }
    }
    return null;
  })();

  useEffect(() => {
    if (!alert || notifPerm !== "granted" || notifiedKey.current === alert.key) return;
    notifiedKey.current = alert.key;
    try {
      const when = alert.offsetMin === 0 ? "now" : `in about ${alert.offsetMin} min`;
      new Notification(`Heat ${alert.level} ${when}`, {
        body: `Streets averaging ${fmtTemp(alert.feelsC, units)} (persona-adjusted).`,
      });
    } catch {
      /* ignore browser notification errors */
    }
  }, [alert, notifPerm, units]);

  if (!alert || dismissedKey === alert.key) return null;

  const askNotify = async () => {
    if (typeof window === "undefined" || !("Notification" in window)) return;
    try {
      const perm = await Notification.requestPermission();
      setNotifPerm(perm);
    } catch {
      /* ignore */
    }
  };

  return (
    <div
      className="glass-strong inline-flex items-center gap-2 rounded-full pl-3 pr-1.5 h-9 text-[12px] text-ink-100 shadow-lg max-w-full"
      style={{ borderColor: `${alert.color}66` }}
      role="status"
    >
      <TriangleAlert size={13} style={{ color: alert.color }} className="shrink-0" />
      <span className="truncate tabular">
        {alert.offsetMin === 0
          ? `Heat ${alert.level.toLowerCase()} now: feels ${fmtTemp(alert.feelsC, units)}`
          : `Heat alert in about ${alert.offsetMin} min: feels ${fmtTemp(alert.feelsC, units)}`}
      </span>
      {notifPerm === "default" && (
        <button
          type="button"
          onClick={askNotify}
          className="press inline-flex items-center gap-1 rounded-full bg-white/[0.1] hover:bg-white/[0.18] px-2 h-6 text-[11px] font-medium text-ink-200 shrink-0"
          title="Enable browser heat alerts"
        >
          <Bell size={11} />
          Notify
        </button>
      )}
      <button
        type="button"
        onClick={() => setDismissedKey(alert.key)}
        className="press grid place-items-center w-6 h-6 rounded-full hover:bg-white/10 text-ink-400 shrink-0"
        aria-label="Dismiss heat alert"
      >
        <X size={12} />
      </button>
    </div>
  );
}
