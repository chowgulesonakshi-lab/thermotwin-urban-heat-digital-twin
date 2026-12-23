"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import { create } from "zustand";
import { api, type ForecastSkill, type Meta, type ZoneData } from "./api";
import { keyframes, SCENARIO, TIMELINE, useClock, useMap, usePrefs } from "./store";
import { getFrame, type DecodedFrame } from "./twin";

function once<T>(fn: () => Promise<T>) {
  let p: Promise<T> | null = null;
  return () => {
    if (!p) {
      p = fn();
      p.catch(() => (p = null));
    }
    return p;
  };
}

export const getMeta = once(api.meta);
const metaOnce = getMeta;
const skillOnce = once(api.forecastSkill);
const zoneOnce = once(api.zone);
const poisOnce = once(api.pois);
const busStopsOnce = once(api.busStops);

function useAsync<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [state, setState] = useState<{ data: T | null; error: string | null; loading: boolean }>({
    data: null,
    error: null,
    loading: true,
  });
  const [retryNonce, setRetryNonce] = useState(0);
  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    // Retry with backoff so the UI recovers by itself when the backend is still booting.
    const attempt = (n: number) =>
      fn()
        .then((data) => alive && setState({ data, error: null, loading: false }))
        .catch((e: Error) => {
          if (!alive) return;
          setState({ data: null, error: e.message, loading: n < 20 });
          if (n < 20) timer = setTimeout(() => attempt(n + 1), Math.min(1000 * 2 ** n, 5000));
        });
    attempt(0);
    return () => {
      alive = false;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, retryNonce]);
  const retry = () => {
    setState((current) => ({ ...current, error: null, loading: true }));
    setRetryNonce((n) => n + 1);
  };
  return { ...state, retry };
}

export const useMeta = () => useAsync<Meta>(metaOnce);
export const useForecastSkill = () => useAsync<ForecastSkill>(skillOnce);
export const useZone = () => useAsync<ZoneData>(zoneOnce);
export const usePois = () => useAsync(poisOnce);
/** Real OSM bus stops. Fetched once and shared — the list does not change. */
export const useBusStops = () => useAsync(busStopsOnce);

/** True once zustand's persisted prefs have loaded from localStorage. */
export function useHydrated() {
  return useSyncExternalStore(
    (cb) => usePrefs.persist.onFinishHydration(cb),
    () => usePrefs.persist.hasHydrated(),
    () => false,
  );
}

/** The live forecast baseline (user's current time, 5-minute resolution). */
export function useBaseTime(): string {
  return useClock((s) => s.base);
}

// ---------- forecast keyframes (shared by map, timeline, insights) ----------
interface FrameState {
  key: string;
  frames: (DecodedFrame | null)[];
  /** Tracks which indices belong to the current `key` (stale frames stay visible until replaced). */
  loadedMask: boolean[];
  loadedCount: number;
  failed: Record<number, string>;
  retryNonce: number;
  put: (key: string, i: number, f: DecodedFrame) => void;
  fail: (key: string, i: number, message: string) => void;
  reset: (key: string) => void;
  retry: () => void;
}

export const useFrames = create<FrameState>()((set) => ({
  key: "",
  frames: TIMELINE.map(() => null),
  loadedMask: TIMELINE.map(() => false),
  loadedCount: 0,
  failed: {},
  retryNonce: 0,
  put: (key, i, f) =>
    set((s) => {
      if (s.key !== key) return s;
      const frames = s.frames.slice();
      frames[i] = f;
      const loadedMask = s.loadedMask.slice();
      loadedMask[i] = true;
      const failed = { ...s.failed };
      delete failed[i];
      return { frames, loadedMask, loadedCount: loadedMask.filter(Boolean).length, failed };
    }),
  fail: (key, i, message) =>
    set((s) => s.key === key ? { failed: { ...s.failed, [i]: message } } : s),
  // Stale-while-revalidate: keep previous frames visible until new ones arrive.
  reset: (key) => set({ key, loadedMask: TIMELINE.map(() => false), loadedCount: 0, failed: {} }),
  retry: () => set((s) => ({ failed: {}, retryNonce: s.retryNonce + 1 })),
}));

/** Mount once: loads every keyframe (Now → +3h) for the current scenario / simulation. */
export function useFrameLoader() {
  const scenario = SCENARIO;
  const base = useBaseTime();
  const simOffset = useMap((s) => s.simOffsetMin);
  const tempDelta = useMap((s) => s.tempDelta);
  const retryNonce = useFrames((s) => s.retryNonce);
  useEffect(() => {
    if (!base) return;
    const key = `${scenario}|${base}|${simOffset}|${tempDelta}`;
    const st = useFrames.getState();
    if (st.key !== key) st.reset(key);
    const current = useFrames.getState();
    // Prioritise the visible frame and bound CPU/memory pressure on the backend.
    // Retry only missing frames; successful keyframes remain cached in the store.
    const nearest = Math.min(TIMELINE.length - 1, Math.round(useMap.getState().timeMin / 15));
    const missing = TIMELINE.map((_, i) => i).filter((i) => !current.loadedMask[i]);
    const queue = [...new Set([nearest, 0, ...missing])].filter((i) => !current.loadedMask[i]);
    let cancelled = false;
    const load = async () => {
      while (!cancelled && queue.length) {
        const i = queue.shift()!;
        try {
          const f = await getFrame(scenario, base, simOffset + TIMELINE[i], tempDelta);
          if (!cancelled) useFrames.getState().put(key, i, f);
        } catch (error) {
          if (!cancelled) {
            const message = error instanceof Error ? error.message : "Forecast frame failed to load.";
            useFrames.getState().fail(key, i, message);
          }
        }
      }
    };
    void load();
    void load();
    return () => { cancelled = true; };
  }, [scenario, base, simOffset, tempDelta, retryNonce]);
}

/** The loaded keyframe nearest to the timeline position (for stats and labels). */
export function useNearestFrame(): DecodedFrame | null {
  const timeMin = useMap((s) => s.timeMin);
  const frames = useFrames((s) => s.frames);
  const { i0, i1, t } = keyframes(timeMin);
  const want = t < 0.5 ? i0 : i1;
  if (frames[want]) return frames[want];
  // fall back to the closest loaded frame
  let best: DecodedFrame | null = null;
  let bd = 1e9;
  frames.forEach((f, i) => {
    if (f && Math.abs(i - want) < bd) {
      best = f;
      bd = Math.abs(i - want);
    }
  });
  return best;
}

/** Ensure a backend user exists for this browser; returns user id. */
export async function ensureUser(seedSample = false): Promise<number> {
  const s = usePrefs.getState();
  let token = s.sessionToken;
  if (!token) {
    token = typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `hm-${Date.now()}-${Math.random()}`;
    s.set({ sessionToken: token });
  }
  const r = await api.setPersona({ session_token: token, persona: s.persona, seed_sample: seedSample });
  if (r.user_id !== s.userId) s.set({ userId: r.user_id });
  return r.user_id;
}
