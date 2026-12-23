"use client";

import {
  ArrowUp, Bus, CornerUpLeft, CornerUpRight, Footprints, GitBranch, Hourglass, MapPin,
  Navigation, Pause, Play, RefreshCw, RotateCcw, Sun, TreePine, TriangleAlert, X,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { rerouteFromHere } from "@/lib/actions";
import type { Route, RouteStep } from "@/lib/api";
import { fmtDist } from "@/lib/heatColorScale";
import { advance, cumulative, replaceNavRoute, shouldAutoReroute, startNavigation, stepAt, stopNavigation, toStepScale, useNav } from "@/lib/navigation";
import { useMap } from "@/lib/store";
import ModeToggle from "./ModeToggle";

/** Maneuver → glyph. Slight and sharp turns reuse the corner arrows, rotated by CSS. */
function ManeuverIcon({ step, size = 30 }: { step: RouteStep; size?: number }) {
  const m = step.maneuver;
  if (m === "walk") return <Footprints size={size} />;
  if (m === "wait") return <Hourglass size={size} />;
  if (m === "ride") return <Bus size={size} />;
  if (m === "uturn") return <RotateCcw size={size} />;
  if (m === "depart") return <Navigation size={size} />;
  if (step.arrival) return <MapPin size={size} />;
  if (m.endsWith("left")) {
    return <CornerUpLeft size={size} className={m.startsWith("slight") ? "-rotate-[18deg]" : ""} />;
  }
  if (m.endsWith("right")) {
    return <CornerUpRight size={size} className={m.startsWith("slight") ? "rotate-[18deg]" : ""} />;
  }
  return <ArrowUp size={size} />;
}

/** Round the way a navigation app does: precise up close, coarse far away. */
function callout(metres: number): string {
  if (metres < 15) return "Now";
  if (metres < 100) return `${Math.round(metres / 10) * 10} m`;
  if (metres < 1000) return `${Math.round(metres / 50) * 50} m`;
  return `${(metres / 1000).toFixed(1)} km`;
}

/**
 * Turn-by-turn guidance, in the shape people already know: the next maneuver large
 * at the top, the one after it underneath, and arrival facts along the bottom.
 *
 * The addition is the sun. The step carries its own exposure, so the HUD can warn
 * that the next stretch is in full sun *before* the walker is standing in it — which
 * is the only moment the warning is any use, and the reason this route was chosen
 * over the faster one in the first place.
 */
export default function NavHud({ route }: { route: Route }) {
  const active = useNav((s) => s.active);
  const progressM = useNav((s) => Math.floor(s.progressM));
  const paused = useNav((s) => s.paused);
  const live = useNav((s) => s.live);
  const offRouteM = useNav((s) => s.offRouteM);
  const simSpeed = useNav((s) => s.simSpeed);
  const rerouteToast = useNav((s) => s.rerouteToast);
  const heatBanner = useNav((s) => s.heatBanner);
  const compare = useMap((s) => s.compare);
  const [altsOpen, setAltsOpen] = useState(false);
  const [rerouting, setRerouting] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const raf = useRef(0);
  const last = useRef(0);

  const geometry = route.geometry;
  // Derived from the geometry, so it is memoised rather than stashed in a ref:
  // a ref written during render is not a cache, it is a value React is free to
  // discard or read at the wrong time.
  const cum = useMemo(() => cumulative(geometry), [geometry]);

  // One animation loop drives progress; the store is the single source the map and
  // this panel both read, so the camera and the instruction can never disagree.
  useEffect(() => {
    if (!active) return;
    last.current = performance.now();
    const tick = (t: number) => {
      const dt = Math.min(0.25, (t - last.current) / 1000);
      if (t - last.current < 1000 / 30) {
        raf.current = requestAnimationFrame(tick);
        return;
      }
      last.current = t;
      advance(route, geometry, cum, dt);
      const ns = useNav.getState();
      if (shouldAutoReroute({
        forceSimulation: ns.forceSimulation,
        offRouteM: ns.offRouteM,
        offRouteSinceMs: ns.offRouteSinceMs,
        lastRerouteMs: ns.lastRerouteMs,
        nowMs: Date.now(),
      })) {
        ns.set({ lastRerouteMs: Date.now(), offRouteSinceMs: null });
        void rerouteFromHere("off-route");
      }
      setNow((previous) => Date.now() - previous >= 1000 ? Date.now() : previous);
      raf.current = requestAnimationFrame(tick);
    };
    raf.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf.current);
  }, [active, route, geometry, cum]);

  if (!active) return null;

  const total = cum[cum.length - 1] ?? route.distance_m;
  const remainingM = Math.max(0, total - progressM);
  // Step boundaries are on the router's own ruler, not the polyline's — see
  // toStepScale for why those differ and what it costs to ignore it.
  const cur = stepAt(route.steps, toStepScale(progressM, total, route.distance_m));
  const next = cur && route.steps[cur.index + 1] ? route.steps[cur.index + 1] : null;
  const arrived = remainingM < 12;

  // Remaining time from the route's own pace, so the ETA agrees with the plan the
  // heat model produced rather than with a generic speed.
  const speedMs = ((route.speed_kmh ?? 5) * 1000) / 3600;
  const remainingMin = remainingM / speedMs / 60;
  const eta = new Date(now + remainingMin * 60_000);
  const hotNext = next && next.exposure > 0.55;

  return (
    <div className="glass-strong rounded-[26px] flex flex-col overflow-hidden w-full max-w-[420px] max-h-full pointer-events-auto">
      <div className="min-h-0 flex-1 overflow-y-auto scroll-thin">
      {/* ── the instruction ── */}
      <div className="flex items-center gap-3.5 p-4 pb-3">
        <span className="grid place-items-center w-14 h-14 rounded-2xl bg-white/[0.1] text-ink-100 shrink-0">
          {arrived ? <MapPin size={30} /> : cur ? <ManeuverIcon step={cur.step} /> : <ArrowUp size={30} />}
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-[26px] font-semibold tracking-[-0.04em] text-ink-100 tabular leading-none">
            {arrived ? "Arrived" : callout(cur?.toEndM ?? 0)}
          </div>
          <div className="text-[13px] text-ink-300 mt-1.5 truncate">
            {arrived ? "You have reached your destination" : (cur?.step.instruction ?? "")}
          </div>
        </div>
      </div>

      {/* ── what comes after, and whether it is in the sun ── */}
      {!arrived && next && (
        <div className="flex items-center gap-2.5 px-4 py-2 border-t border-white/[0.06] text-[12px]">
          <span className="text-ink-500 shrink-0">Then</span>
          <span className="text-ink-400 shrink-0">
            <ManeuverIcon step={next} size={14} />
          </span>
          <span className="text-ink-300 truncate flex-1">{next.road}</span>
          {hotNext && (
            <span className="flex items-center gap-1 text-heat-4 shrink-0" title="That stretch is in direct sun">
              <Sun size={12} aria-hidden />
              full sun
            </span>
          )}
        </div>
      )}

      {/* ── off-route / preview notice ── */}
      {offRouteM > 45 && (
        <div className="flex items-center justify-between gap-2 px-4 py-2 border-t border-white/[0.06] text-[11.5px] text-amber-200">
          <span className="flex items-center gap-2">
            <TriangleAlert size={12} className="shrink-0" aria-hidden />
            <span>You are about {fmtDist(offRouteM)} off the planned route.</span>
          </span>
          <button
            type="button"
            disabled={rerouting}
            onClick={async () => {
              setRerouting(true);
              await rerouteFromHere("manual");
              setRerouting(false);
            }}
            className="press shrink-0 rounded-full bg-amber-300/20 hover:bg-amber-300/30 px-2.5 h-7 text-[11px] font-semibold text-amber-100"
          >
            {rerouting ? "Rerouting…" : "Reroute"}
          </button>
        </div>
      )}

      {/* ── heat-aware reroute banner (B3) ── */}
      {heatBanner && (
        <div className="flex items-center justify-between gap-2 px-4 py-2 border-t border-white/[0.06] bg-emerald-500/10 text-[11.5px] text-emerald-200">
          <span className="min-w-0 truncate">
            Shadier route: risk −{heatBanner.riskDrop}, {heatBanner.extraMin >= 0 ? `+${heatBanner.extraMin}` : heatBanner.extraMin} min
          </span>
          <div className="flex items-center gap-1.5 shrink-0">
            <button
              type="button"
              onClick={() => replaceNavRoute(heatBanner.route, 0)}
              className="press rounded-full bg-emerald-400/25 hover:bg-emerald-400/35 px-2.5 h-7 text-[11px] font-semibold text-emerald-100"
            >
              Switch
            </button>
            <button
              type="button"
              onClick={() => useNav.getState().set({ heatBanner: null, heatBannerDismissedUntilMs: Date.now() + 10 * 60_000 })}
              className="press rounded-full bg-white/[0.08] hover:bg-white/[0.14] px-2.5 h-7 text-[11px] text-ink-300"
            >
              Dismiss
            </button>
          </div>
        </div>
      )}

      {/* ── reroute toast (B1) ── */}
      {rerouteToast && (
        <div className="px-4 py-1.5 border-t border-white/[0.06] bg-white/[0.04] text-[11.5px] text-cool-300">
          {rerouteToast}
        </div>
      )}

      {/* ── arrival facts ── */}
      <div className="flex items-center gap-4 px-4 py-2.5 border-t border-white/[0.06]">
        <div className="leading-none">
          <div className="text-[17px] font-semibold text-ink-100 tabular">{Math.max(0, Math.round(remainingMin))} min</div>
          <div className="text-[10.5px] text-ink-500 mt-1">{fmtDist(remainingM)} left</div>
        </div>
        <div className="leading-none">
          <div className="text-[17px] font-semibold text-ink-100 tabular" suppressHydrationWarning>
            {eta.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}
          </div>
          <div className="text-[10.5px] text-ink-500 mt-1">arrival</div>
        </div>
        <div className="flex-1 min-w-0 text-right">
          <div role="status" className={`text-[10.5px] ${live ? "text-emerald-300" : "text-ink-500"}`}>
            {live ? "Following your position" : `Simulated · ${route.speed_kmh ?? 5} km/h`}
          </div>
          {/* Playback rate, only while the walk is simulated. A real trip moves at
              the speed the body is moving and this has nothing to offer it; a demo
              in front of a room cannot wait fifty minutes for a fifty-minute route. */}
          {!live && (
            <div className="flex items-center gap-1 justify-end mt-1">
              {[1, 4, 12].map((x) => (
                <button
                  key={x}
                  onClick={() => useNav.getState().set({ simSpeed: x })}
                  className={`press px-1.5 h-5 rounded-full text-[10px] font-bold tabular ${
                    simSpeed === x ? "bg-white/[0.16] text-ink-100" : "text-ink-500 hover:text-ink-300"
                  }`}
                  aria-label={`Play the simulation at ${x} times speed`}
                >
                  {x}×
                </button>
              ))}
            </div>
          )}
        </div>
        <button
          onClick={stopNavigation}
          className="press grid place-items-center w-9 h-9 rounded-full bg-white/[0.08] hover:bg-white/[0.14] text-ink-200 shrink-0"
          aria-label="End navigation"
        >
          <X size={16} />
        </button>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2 border-t border-white/[0.06]">
        <ModeToggle />
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            disabled={rerouting}
            onClick={async () => {
              setRerouting(true);
              await rerouteFromHere("here");
              setRerouting(false);
            }}
            className="press flex items-center gap-1 rounded-full bg-white/[0.08] hover:bg-white/[0.14] px-2.5 h-9 text-xs text-ink-200"
            title="Recompute route from your current position"
          >
            <RefreshCw size={12} className={rerouting ? "animate-spin" : ""} />
            Reroute
          </button>
          <button
            type="button"
            onClick={() => setAltsOpen((v) => !v)}
            className="press flex items-center gap-1 rounded-full bg-white/[0.08] hover:bg-white/[0.14] px-2.5 h-9 text-xs text-ink-200"
            aria-expanded={altsOpen}
          >
            <GitBranch size={12} />
            Alternatives
          </button>
          {!live && <button type="button" onClick={() => arrived ? startNavigation(route, { simulate: true }) : useNav.getState().set({ paused: !paused })} aria-label={arrived ? "Replay trip simulation" : paused ? "Resume trip simulation" : "Pause trip simulation"} className="press flex items-center gap-1.5 rounded-full bg-white/[0.08] px-3 h-9 text-xs text-ink-100">
            {arrived ? <RotateCcw size={14} /> : paused ? <Play size={14} /> : <Pause size={14} />}
            {arrived ? "Replay" : paused ? "Resume" : "Pause"}
          </button>}
        </div>
      </div>

      {/* ── B4: manual alternatives list ── */}
      {altsOpen && (
        <div className="px-4 py-2.5 border-t border-white/[0.06] space-y-1.5 bg-white/[0.02]">
          <div className="text-[10.5px] font-bold uppercase tracking-wider text-ink-400">Other routes</div>
          {(compare?.routes ?? []).filter((r) => r.id !== route.id).length === 0 ? (
            <div className="text-[12px] text-ink-400">No alternative routes loaded. Tap Reroute to refresh from here.</div>
          ) : (
            (compare?.routes ?? []).filter((r) => r.id !== route.id).map((alt) => (
              <button
                key={alt.id}
                type="button"
                onClick={() => {
                  replaceNavRoute(alt, 0);
                  useMap.getState().set({ selectedRouteId: alt.id });
                  setAltsOpen(false);
                }}
                className="press w-full flex items-center justify-between gap-2 rounded-2xl bg-white/[0.05] hover:bg-white/[0.1] px-3 py-2 text-left text-[12px]"
              >
                <span className="font-semibold text-ink-100 truncate">{alt.label} · {alt.title}</span>
                <span className="flex items-center gap-2.5 shrink-0 text-ink-300 tabular">
                  <span>{Math.round(alt.duration_min)} min</span>
                  <span>risk {Math.round(alt.heat_risk_score)}</span>
                  <span className="inline-flex items-center gap-0.5 text-cool-300">
                    <TreePine size={11} />
                    {Math.round(alt.metrics.pct_shaded)}%
                  </span>
                </span>
              </button>
            ))
          )}
        </div>
      )}

      {/* ── progress ── */}
      </div>
      <div className="h-1 shrink-0 bg-white/[0.06]">
        <div
          className="h-full transition-[width] duration-200"
          style={{ width: `${total > 0 ? Math.min(100, (progressM / total) * 100) : 0}%`, background: route.color }}
        />
      </div>
    </div>
  );
}

/** The button that starts guidance. Placed with the route, not with the view controls. */
export function StartNavButton({ route }: { route: Route }) {
  const active = useNav((s) => s.active);
  if (active) return null;
  return (
    <button
      onClick={() => {
        import("@/lib/navigation").then((m) => m.startNavigation(route));
      }}
      className="press flex items-center gap-2 rounded-full h-11 px-5 font-semibold text-[13.5px] text-ink-950"
      style={{ background: route.color }}
    >
      <Navigation size={16} />
      Start
    </button>
  );
}
