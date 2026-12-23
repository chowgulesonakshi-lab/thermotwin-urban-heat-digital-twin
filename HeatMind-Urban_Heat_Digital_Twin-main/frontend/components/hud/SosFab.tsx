"use client";

import { LifeBuoy } from "lucide-react";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useNav } from "@/lib/navigation";
import { useMap } from "@/lib/store";

/**
 * Persistent SOS floating button, visible on every screen except onboarding,
 * including during guided navigation. Requires a deliberate action (press-and-hold
 * ~0.8s or two taps within 3s) to prevent accidental opens.
 */
export default function SosFab() {
  const path = usePathname();
  const navActive = useNav((s) => s.active);
  const setMap = useMap((s) => s.set);
  const [armed, setArmed] = useState(false);
  const holdTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const armTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const heldOpened = useRef(false);

  useEffect(() => () => {
    if (holdTimer.current) clearTimeout(holdTimer.current);
    if (armTimer.current) clearTimeout(armTimer.current);
  }, []);

  if (path.startsWith("/onboarding")) return null;

  const openSos = () => {
    setArmed(false);
    if (armTimer.current) clearTimeout(armTimer.current);
    setMap({ emergencyOpen: true });
  };

  const startHold = () => {
    heldOpened.current = false;
    if (holdTimer.current) clearTimeout(holdTimer.current);
    holdTimer.current = setTimeout(() => {
      heldOpened.current = true;
      openSos();
    }, 800);
  };

  const cancelHold = () => {
    if (holdTimer.current) {
      clearTimeout(holdTimer.current);
      holdTimer.current = null;
    }
  };

  const onClick = () => {
    if (heldOpened.current) {
      heldOpened.current = false;
      return;
    }
    if (armed) {
      openSos();
      return;
    }
    setArmed(true);
    if (armTimer.current) clearTimeout(armTimer.current);
    armTimer.current = setTimeout(() => setArmed(false), 3000);
  };

  const isMapHome = path === "/";
  const posClass = navActive
    ? "left-3 top-[max(12px,env(safe-area-inset-top))] md:left-5 md:top-5 z-[55]"
    : isMapHome
      ? "left-3 top-[74px] md:left-auto md:right-5 md:top-[80px] z-[25]"
      : "right-3 bottom-[calc(68px+env(safe-area-inset-bottom))] md:right-5 md:bottom-5 z-[55]";

  const compactMobileMap = isMapHome && !navActive && !armed;

  return (
    <button
      type="button"
      onPointerDown={startHold}
      onPointerUp={cancelHold}
      onPointerLeave={cancelHold}
      onPointerCancel={cancelHold}
      onClick={onClick}
      className={`press hm-sos fixed ${posClass} flex items-center justify-center gap-2 h-11 min-w-[44px] rounded-full ${compactMobileMap ? "w-11 px-0 md:w-auto md:px-3.5" : "px-3.5"} text-[13px] font-semibold shadow-lg transition-all`}
      aria-label={armed ? "Tap again to open Emergency SOS" : "Emergency SOS — tap twice or hold"}
      title="Tap twice or hold to open Emergency SOS"
    >
      <LifeBuoy size={17} />
      <span className={compactMobileMap ? "hidden md:inline" : ""}>{armed ? "Tap again · SOS" : "SOS"}</span>
    </button>
  );
}
