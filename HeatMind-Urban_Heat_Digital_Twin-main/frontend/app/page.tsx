"use client";

import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { X } from "lucide-react";
import BreakSheet from "@/components/hud/BreakSheet";
import EquityToggle from "@/components/hud/EquityToggle";
import HeatAlertBanner from "@/components/hud/HeatAlertBanner";
import { InsightChip, InsightPanel } from "@/components/hud/InsightChip";
import InterventionPanel from "@/components/hud/InterventionPanel";
import MicroRestCard from "@/components/hud/MicroRestCard";
import MyLocation from "@/components/hud/MyLocation";
import ModeToggle from "@/components/hud/ModeToggle";
import ModeSelector from "@/components/hud/ModeSelector";
import NavHud from "@/components/hud/NavHud";
import PersonaHomeCard from "@/components/hud/PersonaHomeCard";
import { ProfileButton, ProfilePanel } from "@/components/hud/Profile";
import RouteSheet from "@/components/hud/RouteSheet";
import SearchPill from "@/components/hud/SearchPill";
import SimStatusChip from "@/components/hud/SimStatusChip";
import SimulateButton from "@/components/hud/SimulateButton";
import SunChip from "@/components/hud/SunChip";
import Timeline from "@/components/hud/Timeline";
import Drawer from "@/components/ui/Drawer";
import { runCompare } from "@/lib/actions";
import { useFrameLoader, useHydrated } from "@/lib/hooks";
import { INTERVENTION_STYLE } from "@/lib/interventionStyle";
import { useClock, useMap, usePrefs, type PickMode } from "@/lib/store";
import { reconcileNavigation, stopNavigation, useNav } from "@/lib/navigation";
import { stopSimulation } from "@/lib/geolocation";
import { useMedia } from "@/lib/useMedia";

const TwinMap = dynamic(() => import("@/components/map/TwinMap"), { ssr: false, loading: () => <div className="absolute inset-0 bg-ink-950" /> });

function pickModeLabel(pickMode: PickMode): string {
  if (pickMode === "origin") return "Tap the map to set the start";
  if (pickMode === "destination") return "Tap the map to set the destination";
  if (pickMode === "trees" || pickMode === "cool_pavement" || pickMode === "shade_structure") {
    return `Tap the map to preview ${INTERVENTION_STYLE[pickMode].short.toLowerCase()} here`;
  }
  return "";
}

export default function Home() {
  const router = useRouter();
  const hydrated = useHydrated();
  const onboarded = usePrefs((s) => s.onboarded);
  const wide = useMedia("(min-width: 768px)");
  const xl = useMedia("(min-width: 1280px)");
  useFrameLoader();

  const panel = useMap((s) => s.panel);
  const compare = useMap((s) => s.compare);
  const sheetOpen = useMap((s) => s.sheetOpen);
  const loading = useMap((s) => s.loading);
  const error = useMap((s) => s.error);
  const pickMode = useMap((s) => s.pickMode);
  const set = useMap((s) => s.set);
  const base = useClock((s) => s.base);
  const origin = useMap((s) => s.origin);
  const destination = useMap((s) => s.destination);
  const navActive = useNav((s) => s.active);
  const navRoute = useNav((s) => (s.active ? s.route : null));
  const close = () => set({ panel: null });

  useEffect(() => {
    if (navActive) reconcileNavigation({ origin, destination });
  }, [navActive, origin, destination]);

  useEffect(() => {
    if (hydrated && !onboarded) router.replace("/onboarding");
  }, [hydrated, onboarded, router]);

  // Own simulation cleanup at the page level: responsive location controls can
  // unmount while a trip is running, without cancelling the position driver.
  useEffect(() => () => {
    stopSimulation();
    stopNavigation();
  }, []);

  // Live re-baselining: every 5 minutes the active trip is re-scored against the new "now".
  const lastBase = useRef(base);
  useEffect(() => {
    if (lastBase.current === base) return;
    lastBase.current = base;
    const m = useMap.getState();
    if (useNav.getState().active) {
      import("@/lib/actions").then((a) => void a.checkHeatReroute());
    } else if (m.origin && m.destination && !m.tempDelta && !m.simOffsetMin) {
      void runCompare({ silent: true });
    }
  }, [base]);

  // Guidance takes the screen. Route comparison, the forecast scrubber and the
  // intervention tools are all planning surfaces — they are answering a question the
  // traveller has already answered by starting, and on a phone held at walking pace
  // they are in the way of the one instruction that matters.
  const sheet = navRoute ? null : compare ? (
    <RouteSheet compare={compare} variant={wide ? "side" : "bottom"} />
  ) : loading ? (
    <div className={`glass-strong skeleton rounded-[26px] ${wide ? "w-full max-w-[340px] h-[200px]" : "w-full h-[112px]"}`} />
  ) : null;

  // Don't flash the map/HUD before the redirect to /onboarding fires (or while prefs are still loading).
  if (!hydrated || !onboarded) return <main className="fixed inset-0 bg-ink-950" />;

  return (
    <main className="fixed inset-0 overflow-clip bg-ink-950">
      <TwinMap />

      {/* ── guidance: NavHud docked bottom-left, clear of the map center & controls ── */}
      {navRoute && (
        <>
          <div className="fixed left-3 right-3 bottom-[max(12px,env(safe-area-inset-bottom))] md:left-5 md:right-auto md:bottom-5 z-40 md:w-[390px] max-w-[420px] max-h-[54dvh] md:max-h-[calc(100dvh-100px)] flex flex-col items-start gap-2 pointer-events-none">
            <div className="pointer-events-auto flex flex-wrap items-center gap-1.5">
              <SimStatusChip />
              {!wide && <HeatAlertBanner />}
            </div>
            <NavHud route={navRoute} />
          </div>

          {wide && (
            <div className="fixed top-5 left-1/2 -translate-x-1/2 z-30 flex flex-col items-center gap-1.5 pointer-events-none max-w-[440px]">
              <div className="pointer-events-auto">
                <HeatAlertBanner />
              </div>
              {(error || pickMode) && (
                <div className="pointer-events-auto glass-strong flex items-center gap-3 rounded-full pl-4 pr-2 h-10 text-[13px] rise-in">
                  <span className={error ? "text-red-300" : "text-cool-300"}>{error ?? pickModeLabel(pickMode)}</span>
                  <button onClick={() => set({ error: null, pickMode: null })} className="grid place-items-center w-7 h-7 rounded-full hover:bg-white/10 text-ink-300" aria-label="Dismiss">
                    <X size={14} />
                  </button>
                </div>
              )}
            </div>
          )}

          {/* Controls stay opposite NavHud: top-right on phones, bottom-right on desktop */}
          <div className={`fixed right-3 md:right-5 z-30 pointer-events-auto flex items-center gap-2 ${wide ? "bottom-5" : "top-[max(12px,env(safe-area-inset-top))]"}`}>
            <SimulateButton compact popover={wide ? "up" : "down"} />
            <MyLocation compact={!wide} popover={wide ? "up" : "down"} />
          </div>
        </>
      )}

      {/* ── top bar: search · (global nav is centred by layout) · view toggles · profile ── */}
      <div className={`fixed top-0 inset-x-0 z-40 p-3 md:p-4 lg:p-5 pt-[max(12px,env(safe-area-inset-top))] pointer-events-none ${navRoute ? "hidden" : ""}`}>
        <div className="flex items-start gap-2.5">
          <div className="pointer-events-auto flex-1 md:flex-none min-w-0">
            <SearchPill />
          </div>
          <div className="pointer-events-auto ml-auto flex items-center gap-2">
            {/* Full-width pills clear GlobalNav at xl+; below that collapse to one compact pill */}
            <div className="hidden md:flex xl:hidden glass rounded-full p-1 gap-0.5">
              <ModeToggle compact />
              <EquityToggle compact />
            </div>
            <div className="hidden xl:block">
              <ModeToggle />
            </div>
            <div className="hidden xl:block">
              <EquityToggle />
            </div>
            <ProfileButton />
          </div>
        </div>
      </div>

      {/* ── status lane: single stack so SimStatusChip, HeatAlertBanner & error/pickMode never collide ── */}
      {!navRoute && (
        <div
          className={`fixed z-[28] pointer-events-none flex flex-col gap-1.5 ${
            wide
              ? "top-[78px] left-[312px] lg:left-[368px] right-[112px] items-center"
              : "top-[74px] left-[64px] right-[68px] items-start"
          }`}
        >
          {(error || pickMode) && (
            <div className="pointer-events-auto glass-strong flex items-center gap-2.5 rounded-full pl-3.5 pr-1.5 h-9 max-w-full text-[12px] rise-in">
              <span className={`truncate ${error ? "text-red-300" : "text-cool-300"}`}>{error ?? pickModeLabel(pickMode)}</span>
              <button onClick={() => set({ error: null, pickMode: null })} className="grid place-items-center w-6 h-6 rounded-full hover:bg-white/10 text-ink-300 shrink-0" aria-label="Dismiss">
                <X size={13} />
              </button>
            </div>
          )}
          <div className="pointer-events-auto flex flex-wrap items-center gap-1.5 max-w-full">
            <SimStatusChip />
            <HeatAlertBanner />
          </div>
        </div>
      )}

      {/* ── phone: one compact control rail on the right edge ── */}
      {!wide && !navRoute && (
        <div className="fixed right-3 top-[74px] z-30 glass rounded-[24px] p-1 flex flex-col gap-0.5">
          <ModeToggle compact />
          <EquityToggle compact />
          <span className="h-px mx-2 bg-white/[0.07]" aria-hidden />
          <InsightChip compact />
          <span className="h-px mx-2 bg-white/[0.07]" aria-hidden />
          <MyLocation compact popover="side" />
          <SimulateButton compact popover="side" />
          <InterventionPanel compact popover="side" />
        </div>
      )}

      {/* ── planning surfaces: single flex lanes so panels never overlap ── */}
      {navRoute ? null : wide ? (
        <>
          {/* Single left dock: top (ModeSelector + RouteSheet) and bottom (Persona + Insight) share height */}
          <div className="fixed top-[80px] lg:top-[84px] bottom-5 left-4 lg:left-5 w-[280px] lg:w-[332px] xl:w-[340px] z-30 flex flex-col justify-between gap-2.5 pointer-events-none">
            <div className="flex-1 min-h-0 flex flex-col items-start gap-2 w-full">
              <div className="pointer-events-auto shrink-0 max-w-full overflow-x-auto no-scrollbar">
                <ModeSelector compact={!xl} />
              </div>
              {sheet && (
                <div className="pointer-events-auto w-full min-h-0 flex flex-col flex-1">
                  {sheet}
                </div>
              )}
            </div>
            <div className="pointer-events-auto shrink-0 flex flex-col items-start gap-2 w-full">
              <MicroRestCard />
              <PersonaHomeCard />
              <InsightChip />
            </div>
          </div>

          {/* Bottom-center timeline (+ SunChip tied above it) and bottom-right action buttons */}
          <div className="fixed bottom-5 left-[312px] lg:left-[368px] right-4 lg:right-5 z-30 pointer-events-none flex items-end gap-3">
            <div className="pointer-events-auto flex-1 min-w-0 flex flex-col items-center gap-1.5">
              <SunChip compact />
              <div className="w-full max-w-[560px]">
                <Timeline compact={!xl} />
              </div>
            </div>
            <div className="pointer-events-auto shrink-0 flex items-end gap-2">
              <InterventionPanel compact={!xl} popover="up" />
              <SimulateButton compact={!xl} popover="up" />
              <MyLocation compact={!xl} popover="up" />
            </div>
          </div>
        </>
      ) : (
        <div className="fixed inset-x-0 bottom-[calc(56px+env(safe-area-inset-bottom))] z-30 px-2 pb-2 flex flex-col gap-1.5 pointer-events-none">
          <div className="pointer-events-auto self-center">
            <MicroRestCard />
          </div>
          {!(sheet && sheetOpen) && (
            <div className="pointer-events-auto">
              <PersonaHomeCard compact />
            </div>
          )}
          <div className="pointer-events-auto self-center max-w-full overflow-x-auto no-scrollbar">
            <ModeSelector compact />
          </div>
          {sheet && <div className="pointer-events-auto">{sheet}</div>}
          <div className="pointer-events-auto">
            <Timeline compact />
          </div>
        </div>
      )}

      {/* ── on-demand drawers ── */}
      <BreakSheet />

      <Drawer open={panel === "insight"} onClose={close} eyebrow="Heat insights · live" title="One number isn't enough">
        <InsightPanel />
      </Drawer>
      <Drawer open={panel === "profile"} onClose={close} eyebrow="Profile" title="You & your settings">
        <ProfilePanel />
      </Drawer>

    </main>
  );
}
