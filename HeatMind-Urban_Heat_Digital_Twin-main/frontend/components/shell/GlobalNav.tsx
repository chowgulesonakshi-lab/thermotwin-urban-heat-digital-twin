"use client";

import { FlaskConical, HeartPulse, LifeBuoy, Map as MapIcon } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useNav } from "@/lib/navigation";
import { useMap } from "@/lib/store";
import CityOpsAdvisory, { CityOpsToggle } from "@/components/hud/CityOpsAdvisory";

// The Planner is a city-scale intervention tool, not something anyone reaches for
// mid-walk, and it was taking a permanent third of the bar on every screen. It is
// still at /planner; it just no longer competes with the two things a person out in
// the heat actually needs. Emergency takes its place because that is the one action
// whose worth is measured in how fast it can be found.
const ITEMS = [
  { href: "/", label: "Twin", shortLabel: "Twin", icon: MapIcon },
  { href: "/passport", label: "Heat Passport", shortLabel: "Passport", icon: HeartPulse },
  { href: "/city-lab", label: "City Lab", shortLabel: "Lab", icon: FlaskConical },
];

/** Top-level navigation, visible on every screen (top pill on desktop, tab bar on phones).
 *  "How it works" lives in the profile drawer instead. */
export default function GlobalNav() {
  const path = usePathname();
  const setMap = useMap((s) => s.set);
  // Guidance owns the screen. Passport and Planner are planning surfaces, and on
  // desktop this pill sits on the top bar.
  const navigating = useNav((s) => s.active);
  if (path.startsWith("/onboarding") || navigating) return null;
  const isOn = (href: string) => (href === "/" ? path === "/" || path.startsWith("/route") : path.startsWith(href));

  return (
    <>
      <CityOpsAdvisory />
      <nav className="hidden md:flex fixed top-4 lg:top-5 left-1/2 -translate-x-1/2 z-[60] glass rounded-full p-1 gap-0.5 max-w-[calc(100vw-440px)]" aria-label="Main">
        {ITEMS.map((it) => {
          const on = isOn(it.href);
          return (
            <Link
              key={it.href}
              href={it.href}
              aria-current={on ? "page" : undefined}
              className={`press flex items-center gap-1.5 h-10 rounded-full px-2.5 lg:px-3 text-[12.5px] lg:text-[13px] font-medium whitespace-nowrap transition-colors ${on ? "bg-white/[0.12] text-ink-100" : "text-ink-300 hover:text-ink-100 hover:bg-white/[0.05]"}`}
              title={it.label}
            >
              <it.icon size={15} />
              <span className="hidden 2xl:inline">{it.label}</span>
              <span className="hidden lg:inline 2xl:hidden">{it.shortLabel}</span>
            </Link>
          );
        })}
        <CityOpsToggle variant="desktop" />
        <button
          onClick={() => setMap({ emergencyOpen: true })}
          className="press hm-sos flex items-center gap-1.5 h-10 rounded-full px-3 text-[12.5px] lg:text-[13px] font-semibold whitespace-nowrap"
          title="Find the nearest water, shade or rest right now"
        >
          <LifeBuoy size={15} />
          <span className="hidden 2xl:inline">Emergency</span>
          <span className="2xl:hidden">SOS</span>
        </button>
      </nav>

      <nav
        className="md:hidden fixed bottom-0 inset-x-0 z-[60] flex items-stretch h-[calc(56px+env(safe-area-inset-bottom))] pb-[env(safe-area-inset-bottom)] bg-ink-950/90 backdrop-blur-2xl border-t border-white/[0.06]"
        aria-label="Main"
      >
        {ITEMS.map((it) => {
          const on = isOn(it.href);
          return (
            <Link key={it.href} href={it.href} aria-current={on ? "page" : undefined} className={`flex-1 flex flex-col items-center justify-center gap-1 ${on ? "text-ink-100" : "text-ink-400"}`}>
              <it.icon size={19} />
              <span className="text-[10.5px] font-medium">{it.shortLabel}</span>
            </Link>
          );
        })}
        <CityOpsToggle variant="mobile" />
        <button
          onClick={() => setMap({ emergencyOpen: true })}
          className="flex-1 flex flex-col items-center justify-center gap-1 text-[#ff8a7a]"
          aria-label="Emergency — nearest water, shade or rest"
        >
          <LifeBuoy size={19} />
          <span className="text-[10.5px] font-semibold">SOS</span>
        </button>
      </nav>
    </>
  );
}
