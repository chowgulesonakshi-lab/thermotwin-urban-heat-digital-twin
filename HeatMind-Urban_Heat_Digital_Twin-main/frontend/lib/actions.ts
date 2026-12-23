"use client";

import { api, ApiError, type CompareResult, type InterventionKind, type InterventionResult, type Route, type TravelMode } from "./api";
import { useGeo } from "./geolocation";
import { alongRoute, cumulative, reconcileNavigation, replaceNavRoute, stopNavigation, useNav } from "./navigation";
import { SCENARIO, TIMELINE, useClock, useMap, usePrefs, type Endpoint } from "./store";

let seq = 0;

/**
 * Compare routes for the current origin/destination/persona, anchored to the live clock.
 * `silent` re-baselines an existing trip (keeps the timeline position and selected route slot).
 * Active simulation offsets (tempDelta / simOffsetMin) are preserved and re-applied.
 */
export async function runCompare(opts: { silent?: boolean } = {}) {
  const m = useMap.getState();
  const p = usePrefs.getState();
  if (!m.origin || !m.destination) return;
  const my = ++seq;
  if (!opts.silent) m.set({ loading: true, error: null });
  try {
    const base = useClock.getState().base;
    let r = await api.compare({ origin: m.origin, destination: m.destination, persona: p.persona, mode: p.mode, senior: p.seniorMode, scenario: SCENARIO, depart_at: base });
    if (my !== seq) return;
    const cur = useMap.getState();
    const prevLabel = cur.compare?.routes.find((x) => x.id === cur.selectedRouteId)?.label;
    const keep = opts.silent && prevLabel ? r.routes.find((x) => x.label === prevLabel)?.id : undefined;
    const anchorCompareId = r.compare_id;
    let selectedRouteId = keep ?? r.recommended_id;

    // Preserve active simulation across re-plans (mode switch, pin drag, persona change).
    if (cur.simOffsetMin !== 0 || cur.tempDelta !== 0) {
      r = await api.simulate({
        compare_id: anchorCompareId,
        route_id: selectedRouteId,
        simulate: { time_offset_min: cur.simOffsetMin, temp_delta_c: cur.tempDelta },
      });
      if (my !== seq) return;
      selectedRouteId = r.simulation?.reroute?.current_route_id ?? r.recommended_id;
    }

    cur.set({
      compare: r,
      anchorCompareId,
      selectedRouteId,
      loading: false,
      ...(opts.silent ? {} : { timeMin: 0, routeView: "list" as const, sheetOpen: typeof window === "undefined" || window.innerWidth >= 768 }),
    });
  } catch (e) {
    if (my !== seq) return;
    useMap.getState().set({ loading: false, error: e instanceof ApiError ? e.message : "Could not reach the HeatMind engine. Is the backend running on :8000?" });
  }
}

export async function runSimulate(timeOffsetMin: number, tempDelta: number) {
  const m = useMap.getState();
  m.set({ simOffsetMin: timeOffsetMin, tempDelta });
  if (!m.compare) return null;
  m.set({ loading: true, error: null });
  try {
    const r = await api.simulate({
      compare_id: m.anchorCompareId ?? m.compare.compare_id,
      route_id: m.selectedRouteId ?? undefined,
      simulate: { time_offset_min: timeOffsetMin, temp_delta_c: tempDelta },
    });
    // Keep the originally-planned trip as the anchor for further simulations
    useMap.getState().set({ compare: r, loading: false, selectedRouteId: r.simulation?.reroute?.current_route_id ?? r.recommended_id });
    if (useNav.getState().active) void checkHeatReroute(r);
    return r;
  } catch (e) {
    useMap.getState().set({ loading: false, error: e instanceof ApiError ? e.message : "Simulation failed" });
    return null;
  }
}

/**
 * Switch travel mode and re-plan.
 *
 * The whole comparison is recomputed rather than rescaled: a different mode is a
 * different set of usable streets, not the same route at a different speed. A car
 * cannot take the campus footpath the walking route went down, so its geometry,
 * its time and its heat exposure all change together.
 */
export function setMode(mode: TravelMode) {
  if (usePrefs.getState().mode === mode) return;
  usePrefs.getState().set({ mode });
  const m = useMap.getState();
  if (m.origin && m.destination) void runCompare();
}

export function setEndpoint(which: "origin" | "destination", ep: Endpoint | null) {
  const m = useMap.getState();
  m.set({ [which]: ep, pickMode: null } as Partial<ReturnType<typeof useMap.getState>>);
  const s = useMap.getState();
  reconcileNavigation({ origin: s.origin, destination: s.destination });
  if (s.origin && s.destination) void runCompare();
}

export function clearTrip() {
  stopNavigation();
  useMap.getState().set({
    origin: null,
    destination: null,
    compare: null,
    anchorCompareId: null,
    selectedRouteId: null,
    routeView: "list",
    pickMode: null,
    error: null,
    timeMin: 0,
    simOffsetMin: 0,
    tempDelta: 0,
  });
}

/** SDG 13/15 Intervention Simulator — "what if we fixed this street?" */
export async function runIntervention(lat: number, lon: number, kind: InterventionKind): Promise<InterventionResult | null> {
  const m = useMap.getState();
  const base = useClock.getState().base;
  const offset = m.simOffsetMin + TIMELINE[Math.min(TIMELINE.length - 1, Math.round(m.timeMin / 15))];
  m.set({ interventionBusy: true });
  try {
    const r = await api.intervene({ lat, lon, kind, scenario: SCENARIO, time: base, offset_min: offset, temp_delta: m.tempDelta });
    useMap.getState().set({ interventionResults: [...useMap.getState().interventionResults, r], interventionBusy: false });
    return r;
  } catch (e) {
    useMap.getState().set({ interventionBusy: false, error: e instanceof ApiError ? e.message : "Could not simulate that intervention here." });
    return null;
  }
}

export function clearInterventions() {
  useMap.getState().set({ interventionResults: [], pickMode: null });
}

export function resetSimulation() {
  const m = useMap.getState();
  m.set({ simOffsetMin: 0, tempDelta: 0 });
  if (m.origin && m.destination) void runCompare();
}

function currentPositionEndpoint(): Endpoint | null {
  const geo = useGeo.getState();
  if (geo.lat != null && geo.lon != null && (geo.status === "inside" || geo.status === "simulated")) {
    return { lat: geo.lat, lon: geo.lon, label: "Current position" };
  }
  const nav = useNav.getState();
  if (nav.route && nav.route.geometry.length >= 2) {
    const cum = cumulative(nav.route.geometry);
    const along = alongRoute(nav.route.geometry, cum, nav.progressM);
    return { lat: along.position[0], lon: along.position[1], label: "Current position" };
  }
  return useMap.getState().origin;
}

let toastTimer: ReturnType<typeof setTimeout> | null = null;
function showNavToast(msg: string) {
  useNav.getState().set({ rerouteToast: msg });
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    if (useNav.getState().rerouteToast === msg) useNav.getState().set({ rerouteToast: null });
  }, 5000);
}

/** B1/C5: Reroute from current position, optionally to a new destination (e.g. nearest water POI). */
export async function rerouteFromHere(reason: string, overrideDest?: Endpoint): Promise<Route | null> {
  const m = useMap.getState();
  const p = usePrefs.getState();
  const nav = useNav.getState();
  const origin = currentPositionEndpoint();
  const destination = overrideDest ?? m.destination;
  if (!origin || !destination) return null;

  if (overrideDest) m.set({ destination: overrideDest });
  m.set({ loading: true, error: null });
  try {
    const base = useClock.getState().base;
    let r = await api.compare({
      origin,
      destination,
      persona: p.persona,
      mode: p.mode,
      senior: p.seniorMode,
      scenario: SCENARIO,
      depart_at: base,
    });
    const anchorCompareId = r.compare_id;
    const cur = useMap.getState();
    if (cur.simOffsetMin !== 0 || cur.tempDelta !== 0) {
      r = await api.simulate({
        compare_id: anchorCompareId,
        route_id: r.recommended_id,
        simulate: { time_offset_min: cur.simOffsetMin, temp_delta_c: cur.tempDelta },
      });
    }
    const nextRoute = r.routes.find((x) => x.id === r.recommended_id) ?? r.routes[0];
    if (!nextRoute) {
      useMap.getState().set({ loading: false });
      return null;
    }
    const prevMin = nav.route?.duration_min ?? nextRoute.duration_min;
    const diffMin = Math.round(nextRoute.duration_min - prevMin);
    const diffStr = diffMin === 0 ? "" : diffMin > 0 ? `, +${diffMin} min` : `, ${diffMin} min`;
    useMap.getState().set({ compare: r, anchorCompareId, selectedRouteId: nextRoute.id, loading: false });
    replaceNavRoute(nextRoute, 0);
    showNavToast(`Rerouted (${reason}): ${nextRoute.title.toLowerCase()}${diffStr}`);
    return nextRoute;
  } catch (e) {
    useMap.getState().set({ loading: false, error: e instanceof ApiError ? e.message : "Reroute failed" });
    return null;
  }
}

/** B3: Re-score alternatives from current position and surface a heat-aware reroute banner if risk drops >= 5. */
export async function checkHeatReroute(precomputed?: CompareResult): Promise<void> {
  const nav = useNav.getState();
  if (!nav.active || !nav.route) return;
  if (Date.now() < nav.heatBannerDismissedUntilMs) return;

  let r = precomputed;
  if (!r) {
    const m = useMap.getState();
    const p = usePrefs.getState();
    const origin = currentPositionEndpoint();
    if (!origin || !m.destination) return;
    try {
      const base = useClock.getState().base;
      r = await api.compare({
        origin,
        destination: m.destination,
        persona: p.persona,
        mode: p.mode,
        senior: p.seniorMode,
        scenario: SCENARIO,
        depart_at: base,
      });
      if (m.simOffsetMin !== 0 || m.tempDelta !== 0) {
        r = await api.simulate({
          compare_id: r.compare_id,
          route_id: r.recommended_id,
          simulate: { time_offset_min: m.simOffsetMin, temp_delta_c: m.tempDelta },
        });
      }
      useMap.getState().set({ compare: r });
    } catch {
      return;
    }
  }

  const curNav = useNav.getState();
  if (!curNav.active || !curNav.route) return;
  const rec = r.routes.find((x) => x.id === r.recommended_id);
  if (!rec || rec.label === curNav.route.label) return;
  const riskDrop = curNav.route.heat_risk_score - rec.heat_risk_score;
  if (riskDrop >= 5) {
    curNav.set({
      heatBanner: {
        route: rec,
        riskDrop: Math.round(riskDrop),
        extraMin: Math.round(rec.duration_min - curNav.route.duration_min),
      },
    });
  }
}
