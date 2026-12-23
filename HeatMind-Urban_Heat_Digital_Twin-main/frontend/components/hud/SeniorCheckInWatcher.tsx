"use client";

import { HeartPulse, ThumbsUp, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { logSosEvent } from "@/lib/sosLog";
import { useMap, usePrefs } from "@/lib/store";

/**
 * C4: Senior check-in timer. While seniorMode or senior persona is active,
 * prompts "Are you okay?" every `seniorCheckInMin` minutes. If unanswered
 * for 60s, escalates on screen to the SOS sheet without claiming to notify anyone.
 */
export default function SeniorCheckInWatcher() {
  const persona = usePrefs((s) => s.persona);
  const seniorMode = usePrefs((s) => s.seniorMode);
  const intervalMin = usePrefs((s) => s.seniorCheckInMin);
  const setMap = useMap((s) => s.set);
  const active = seniorMode || persona === "senior";

  const [promptOpen, setPromptOpen] = useState(false);
  const [countdown, setCountdown] = useState(60);
  const lastCheckMs = useRef<number>(0);

  useEffect(() => {
    if (!active) return;
    if (!lastCheckMs.current) lastCheckMs.current = Date.now();
    const id = setInterval(() => {
      const elapsedMs = Date.now() - lastCheckMs.current;
      if (!promptOpen && elapsedMs >= Math.max(1, intervalMin) * 60_000) {
        setPromptOpen(true);
        setCountdown(60);
      }
    }, 5000);
    return () => clearInterval(id);
  }, [active, intervalMin, promptOpen]);

  useEffect(() => {
    if (!promptOpen) return;
    const id = setInterval(() => {
      setCountdown((c) => {
        if (c <= 1) {
          setPromptOpen(false);
          lastCheckMs.current = Date.now();
          logSosEvent({ kind: "checkin_escalated", persona, note: "Unanswered check-in escalated to SOS sheet" });
          setMap({ emergencyOpen: true });
          return 0;
        }
        return c - 1;
      });
    }, 1000);
    return () => clearInterval(id);
  }, [promptOpen, persona, setMap]);

  if (!active || !promptOpen) return null;

  return (
    <div className="fixed top-[76px] inset-x-3 md:inset-x-auto md:top-[136px] md:right-5 md:w-[340px] z-[75] flex justify-center md:justify-end pointer-events-none">
      <div className="glass-strong pointer-events-auto rounded-[24px] p-4 w-full max-w-[360px] pop-in border border-pink-400/30">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <span className="grid place-items-center w-9 h-9 rounded-full bg-pink-400/20 text-pink-300">
              <HeartPulse size={18} />
            </span>
            <div>
              <div className="text-[14px] font-semibold text-ink-100">Are you okay?</div>
              <div className="text-[11.5px] text-ink-400 tabular">
                Opening SOS sheet in {countdown}s if unanswered
              </div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => {
              setPromptOpen(false);
              lastCheckMs.current = Date.now();
            }}
            className="grid place-items-center w-7 h-7 rounded-full hover:bg-white/10 text-ink-400"
            aria-label="Dismiss check-in"
          >
            <X size={14} />
          </button>
        </div>
        <div className="grid grid-cols-2 gap-2 mt-3">
          <button
            type="button"
            onClick={() => {
              setPromptOpen(false);
              lastCheckMs.current = Date.now();
              logSosEvent({ kind: "checkin_ok", persona });
            }}
            className="press flex items-center justify-center gap-1.5 h-11 rounded-full bg-emerald-500/20 hover:bg-emerald-500/30 text-[13px] font-semibold text-emerald-200"
          >
            <ThumbsUp size={15} />
            I&apos;m okay
          </button>
          <button
            type="button"
            onClick={() => {
              setPromptOpen(false);
              lastCheckMs.current = Date.now();
              logSosEvent({ kind: "need_help", persona });
              setMap({ emergencyOpen: true });
            }}
            className="press hm-sos flex items-center justify-center h-11 rounded-full text-[13px] font-semibold"
          >
            Open SOS
          </button>
        </div>
      </div>
    </div>
  );
}
