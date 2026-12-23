"use client";

import { Clock, Droplets, HardHat, Phone, Plus, RotateCcw, Thermometer, Timer, X } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { fmtTemp } from "@/lib/heatColorScale";
import { useFrames } from "@/lib/hooks";
import { recommendRestPoint } from "@/lib/microRest";
import { bestDeparture, personaOf, type PersonaModuleId } from "@/lib/personas";
import { logSosEvent } from "@/lib/sosLog";
import { TIMELINE, useClock, usePrefs } from "@/lib/store";

function ModuleBestDeparture() {
  const frames = useFrames((s) => s.frames);
  const base = useClock((s) => s.base);
  const classTimes = usePrefs((s) => s.classTimes);
  const units = usePrefs((s) => s.units);
  const setPrefs = usePrefs((s) => s.set);
  const [newTime, setNewTime] = useState("13:05");

  const advice = useMemo(() => bestDeparture(frames, TIMELINE, base, classTimes), [frames, base, classTimes]);

  const addTime = () => {
    if (!newTime || classTimes.includes(newTime) || classTimes.length >= 3) return;
    setPrefs({ classTimes: [...classTimes, newTime].sort() });
  };

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] font-bold uppercase tracking-wider text-ink-400">Best time to walk</span>
        {classTimes.length < 3 && (
          <div className="flex items-center gap-1">
            <input
              type="time"
              value={newTime}
              onChange={(e) => setNewTime(e.target.value)}
              className="h-7 rounded-lg bg-white/[0.06] px-1.5 text-[11px] text-ink-100 outline-none"
              aria-label="Class time"
            />
            <button
              type="button"
              onClick={addTime}
              className="press grid place-items-center w-7 h-7 rounded-lg bg-white/[0.1] hover:bg-white/[0.18] text-ink-100"
              aria-label="Add class time"
            >
              <Plus size={12} />
            </button>
          </div>
        )}
      </div>
      {classTimes.length > 0 && (
        <div className="flex flex-wrap gap-1">
          {classTimes.map((t) => (
            <span key={t} className="inline-flex items-center gap-1 rounded-full bg-white/[0.07] px-2 py-0.5 text-[11px] text-ink-200 tabular">
              {t}
              <button type="button" onClick={() => setPrefs({ classTimes: classTimes.filter((x) => x !== t) })} aria-label={`Remove ${t}`}>
                <X size={10} />
              </button>
            </span>
          ))}
        </div>
      )}
      {advice ? (
        <p className="text-[12.5px] text-ink-100 leading-snug">
          Leave <strong className="text-cool-300">{advice.bestLabel}</strong>:{" "}
          {advice.deltaC > 0.1
            ? `${advice.deltaC.toFixed(1)}°C cooler than ${advice.compareLabel}`
            : `coolest window in the next 3h (${fmtTemp(advice.bestTempC, units)})`}
        </p>
      ) : (
        <p className="text-[12px] text-ink-400">Loading 3h forecast windows…</p>
      )}
    </div>
  );
}

function ModuleHydrationTip() {
  return (
    <div className="flex items-center gap-2 text-[11.5px] text-ink-300">
      <Droplets size={13} className="text-sky-glow shrink-0" />
      <span>Carry water between buildings; shaded paths save up to 4°C feels-like.</span>
    </div>
  );
}

function ModuleWorkerShift() {
  const shiftStart = usePrefs((s) => s.shiftStart);
  const shiftEnd = usePrefs((s) => s.shiftEnd);
  const setPrefs = usePrefs((s) => s.set);
  const [hydratedAt, setHydratedAt] = useState<number>(() => Date.now());
  const now = useClock((s) => s.now);
  const minsSinceDrink = Math.max(0, Math.floor((now - hydratedAt) / 60_000));
  const due = minsSinceDrink >= 45;

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2 text-[11.5px]">
        <span className="text-ink-400 flex items-center gap-1"><HardHat size={12} /> Shift</span>
        <div className="flex items-center gap-1">
          <input type="time" value={shiftStart} onChange={(e) => setPrefs({ shiftStart: e.target.value })} className="h-7 rounded-lg bg-white/[0.06] px-1.5 text-[11px] text-ink-100" aria-label="Shift start" />
          <span className="text-ink-500">–</span>
          <input type="time" value={shiftEnd} onChange={(e) => setPrefs({ shiftEnd: e.target.value })} className="h-7 rounded-lg bg-white/[0.06] px-1.5 text-[11px] text-ink-100" aria-label="Shift end" />
        </div>
      </div>
      <div className="flex items-center justify-between gap-2 rounded-xl bg-white/[0.05] px-2.5 py-2">
        <span className={`text-[12px] tabular ${due ? "text-amber-300 font-semibold" : "text-ink-200"}`}>
          <Droplets size={12} className="inline mr-1 text-sky-glow" />
          {due ? `Hydration due (${minsSinceDrink}m)` : `Hydrated ${minsSinceDrink}m ago`}
        </span>
        <button type="button" onClick={() => setHydratedAt(Date.now())} className="press rounded-full bg-white/[0.1] hover:bg-white/[0.18] px-2.5 h-7 text-[11px] font-semibold text-ink-100">
          Log drink
        </button>
      </div>
    </div>
  );
}

function ModuleWbgtGuidance() {
  return (
    <div className="flex items-center justify-between gap-2 text-[11.5px] text-ink-300">
      <span>NIOSH WBGT work/rest guidance</span>
      <Link href="/passport" className="text-cool-300 font-medium hover:underline">View table →</Link>
    </div>
  );
}

function ModuleSeniorCheckin() {
  const interval = usePrefs((s) => s.seniorCheckInMin);
  const contact = usePrefs((s) => s.emergencyContact);
  const [lastOk, setLastOk] = useState<number>(() => Date.now());
  const now = useClock((s) => s.now);
  const minsLeft = Math.max(0, interval - Math.floor((now - lastOk) / 60_000));

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <span className="text-[12px] text-ink-200 tabular">Next check-in in {minsLeft} min</span>
        <button
          type="button"
          onClick={() => {
            setLastOk(Date.now());
            logSosEvent({ kind: "checkin_ok", persona: "senior", note: "Manual home card check-in" });
          }}
          className="press rounded-full bg-emerald-500/20 hover:bg-emerald-500/30 px-3 h-7 text-[11px] font-semibold text-emerald-200"
        >
          I&apos;m okay
        </button>
      </div>
      {contact?.phone && (
        <a href={`tel:${contact.phone}`} className="press flex items-center justify-center gap-1.5 h-8 rounded-full bg-white/[0.08] hover:bg-white/[0.14] text-[11.5px] font-medium text-ink-100">
          <Phone size={12} /> Call {contact.name || "Caregiver"}
        </a>
      )}
    </div>
  );
}

function ModuleCoolestHour() {
  const frames = useFrames((s) => s.frames);
  const base = useClock((s) => s.base);
  const units = usePrefs((s) => s.units);
  const coolest = useMemo(() => {
    let bestIdx = -1;
    let bestC = Infinity;
    frames.forEach((f, i) => {
      if (!f) return;
      if (f.stats.street_mean_c < bestC) {
        bestIdx = i;
        bestC = f.stats.street_mean_c;
      }
    });
    if (bestIdx < 0) return null;
    const ms = new Date(base).getTime() + (TIMELINE[bestIdx] ?? 0) * 60_000;
    return {
      time: new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      temp: fmtTemp(bestC, units),
    };
  }, [frames, base, units]);

  return (
    <div className="flex items-center justify-between text-[11.5px] text-ink-300">
      <span className="flex items-center gap-1"><Clock size={12} className="text-cool-300" /> Coolest window (3h)</span>
      <span className="font-semibold text-ink-100 tabular">{coolest ? `${coolest.time} · ${coolest.temp}` : "Loading…"}</span>
    </div>
  );
}

function ModuleCyclistRideWindow() {
  return <ModuleCoolestHour />;
}

function ModuleAsphaltHeatNote() {
  return (
    <div className="flex items-center gap-2 text-[11.5px] text-amber-200/90">
      <Thermometer size={13} className="shrink-0 text-heat-4" />
      <span>Asphalt radiates up to +22°C above air in direct sun — prefer tree-lined lanes.</span>
    </div>
  );
}

function ModuleRiderShift() {
  const online = usePrefs((s) => s.riderOnline);
  const lastRestMs = usePrefs((s) => s.riderLastRestMs);
  const setPrefs = usePrefs((s) => s.set);
  const now = useClock((s) => s.now);
  const restInterval = personaOf("gig_worker").defaults.restIntervalMin ?? 30;

  const minsSinceRest = online && lastRestMs ? Math.max(0, Math.floor((now - lastRestMs) / 60_000)) : 0;
  const restDue = online && minsSinceRest >= restInterval;
  const restPoint = useMemo(
    () => (restDue ? recommendRestPoint({ event: "shift_rest_due", label: "Rest due", duration_min: 10 }) : null),
    [restDue],
  );

  const toggleOnline = () => {
    if (!online) {
      setPrefs({ riderOnline: true, riderLastRestMs: Date.now() });
    } else {
      setPrefs({ riderOnline: false });
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between gap-2">
        <div>
          <div className="text-[11px] font-bold uppercase tracking-wider text-ink-400">Manual shift tracking</div>
          <div className="text-[12px] text-ink-200 tabular mt-0.5">
            {online ? `${minsSinceRest} / ${restInterval} min since rest` : "Shift offline"}
          </div>
        </div>
        <button
          type="button"
          onClick={toggleOnline}
          className={`press rounded-full px-3 h-8 text-[11.5px] font-semibold ${
            online ? "bg-emerald-500/25 text-emerald-200" : "bg-white/[0.1] text-ink-200"
          }`}
        >
          {online ? "Online" : "Go online"}
        </button>
      </div>
      {online && (
        <div className="flex items-center justify-between gap-2 rounded-xl bg-white/[0.05] px-2.5 py-2">
          <span className={`text-[11.5px] ${restDue ? "text-amber-200 font-medium" : "text-ink-300"}`}>
            <Timer size={12} className="inline mr-1" />
            {restDue
              ? restPoint
                ? `Rest due — ${restPoint.name} (${restPoint.travel_time_min}m)`
                : "Rest due — pull into shade"
              : `Next rest nudge in ${Math.max(1, restInterval - minsSinceRest)}m`}
          </span>
          <button
            type="button"
            onClick={() => setPrefs({ riderLastRestMs: Date.now() })}
            className="press inline-flex items-center gap-1 rounded-full bg-white/[0.1] hover:bg-white/[0.18] px-2.5 h-7 text-[11px] font-semibold text-ink-100 shrink-0"
          >
            <RotateCcw size={10} />
            Took rest
          </button>
        </div>
      )}
    </div>
  );
}

const MODULE_MAP: Record<PersonaModuleId, React.FC> = {
  best_departure: ModuleBestDeparture,
  hydration_tip: ModuleHydrationTip,
  worker_shift: ModuleWorkerShift,
  wbgt_guidance: ModuleWbgtGuidance,
  senior_checkin: ModuleSeniorCheckin,
  coolest_hour: ModuleCoolestHour,
  cyclist_ride_window: ModuleCyclistRideWindow,
  asphalt_heat_note: ModuleAsphaltHeatNote,
  rider_shift: ModuleRiderShift,
  micro_rest: () => null, // MicroRestCard renders alongside when active
};

/** Config-driven Persona Home card rendered from `personaOf(persona).modules`. */
export default function PersonaHomeCard({ compact = false }: { compact?: boolean }) {
  const persona = usePrefs((s) => s.persona);
  const cfg = personaOf(persona);
  const [collapsed, setCollapsed] = useState(true);

  return (
    <div className={`glass rounded-[22px] ${compact ? "px-3 py-2" : "px-3.5 py-2.5"} text-left w-full`}>
      <button
        type="button"
        onClick={() => setCollapsed((c) => !c)}
        className="w-full flex items-center justify-between gap-2 text-left"
      >
        <span className="flex items-center gap-2">
          <span className="grid place-items-center w-6 h-6 rounded-full" style={{ background: `${cfg.accent}22`, color: cfg.accent }}>
            <cfg.icon size={13} />
          </span>
          <span className="text-[12.5px] font-semibold text-ink-100">{cfg.label}</span>
        </span>
        <span className="text-[10.5px] text-ink-400">{collapsed ? "Show" : "Hide"}</span>
      </button>
      {!collapsed && (
        <div className="mt-2.5 pt-2.5 border-t border-white/[0.06] space-y-2.5">
          {cfg.modules.map((id) => {
            const Comp = MODULE_MAP[id];
            return <Comp key={id} />;
          })}
        </div>
      )}
    </div>
  );
}
