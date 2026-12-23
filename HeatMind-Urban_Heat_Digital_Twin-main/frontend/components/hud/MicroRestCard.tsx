"use client";

import { Timer, X } from "lucide-react";
import { recommendRestPoint, useMicroRest } from "@/lib/microRest";
import { personaOf } from "@/lib/personas";
import { usePrefs } from "@/lib/store";

/**
 * Config-driven micro-rest card (replaces the old 6s mock timer).
 * Shown only when the active persona declares `"micro_rest"` in `modules`.
 */
export default function MicroRestCard() {
  const persona = usePrefs((s) => s.persona);
  const active = useMicroRest((s) => s.active);
  const dismiss = useMicroRest((s) => s.dismiss);
  const applies = personaOf(persona).modules.includes("micro_rest");

  if (!applies || !active) return null;

  const point = recommendRestPoint(active);

  return (
    <div className="glass-strong rounded-[22px] px-3.5 py-3 w-[min(340px,calc(100vw-28px))] pop-in">
      <div className="flex items-start gap-2.5">
        <span className="grid place-items-center w-8 h-8 rounded-full shrink-0" style={{ background: "rgba(221,19,103,.16)", color: "#ff7aa8" }}>
          <Timer size={15} />
        </span>
        <div className="flex-1 min-w-0">
          <div className="text-[10.5px] font-bold uppercase tracking-wider text-cool-400 mb-0.5">
            Micro-rest · scheduling
          </div>
          {point ? (
            <p className="text-[13px] text-ink-100 leading-snug">
              {active.label} ~{active.duration_min} min — <strong className="font-semibold">{point.name}</strong>{" "}
              {point.travel_time_min} min away, {point.amenities.join(" + ")}, back in time.
            </p>
          ) : (
            <p className="text-[13px] text-ink-200 leading-snug">
              {active.label} ~{active.duration_min} min — too short to reach anywhere and return. Stay
              in whatever shade you have.
            </p>
          )}
        </div>
        <button
          onClick={dismiss}
          className="press grid place-items-center w-6 h-6 rounded-full hover:bg-white/10 text-ink-400 shrink-0"
          aria-label="Dismiss"
        >
          <X size={12} />
        </button>
      </div>
    </div>
  );
}
