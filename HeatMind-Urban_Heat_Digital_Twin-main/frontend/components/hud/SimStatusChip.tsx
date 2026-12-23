"use client";

import { RotateCcw, Zap } from "lucide-react";
import { resetSimulation } from "@/lib/actions";
import { fmtDelta } from "@/lib/heatColorScale";
import { useFrames } from "@/lib/hooks";
import { TIMELINE, useMap, usePrefs } from "@/lib/store";

/**
 * Persistent chip shown whenever a temperature or time simulation is active,
 * including during guided navigation, with frame loading progress and one-tap reset.
 */
export default function SimStatusChip() {
  const tempDelta = useMap((s) => s.tempDelta);
  const simOffsetMin = useMap((s) => s.simOffsetMin);
  const units = usePrefs((s) => s.units);
  const loadedCount = useFrames((s) => s.loadedCount);
  const totalCount = TIMELINE.length;

  if (tempDelta === 0 && simOffsetMin === 0) return null;

  const parts: string[] = [];
  if (tempDelta !== 0) parts.push(fmtDelta(tempDelta, units, 0));
  if (simOffsetMin !== 0) parts.push(`${simOffsetMin > 0 ? "+" : ""}${simOffsetMin}m`);

  return (
    <div
      className="glass-strong inline-flex items-center gap-2 rounded-full pl-3 pr-1.5 h-9 text-[12px] font-medium text-ink-100 shadow-lg"
      style={{ borderColor: "rgba(251, 138, 31, 0.45)" }}
      role="status"
      aria-live="polite"
    >
      <Zap size={13} className="text-heat-4 shrink-0" fill="currentColor" />
      <span className="tabular">
        Simulating {parts.join(" · ")}
        {loadedCount < totalCount ? ` · ${loadedCount}/${totalCount}` : ""}
      </span>
      <button
        type="button"
        onClick={() => resetSimulation()}
        className="press inline-flex items-center gap-1 rounded-full bg-white/[0.1] hover:bg-white/[0.18] px-2.5 h-6 text-[11px] font-semibold text-ink-100"
        aria-label="Reset simulation"
      >
        <RotateCcw size={11} />
        Reset
      </button>
    </div>
  );
}
