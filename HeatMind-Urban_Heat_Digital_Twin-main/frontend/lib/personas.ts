import { Bike, GraduationCap, HardHat, HeartPulse, Package } from "lucide-react";
import type { Persona } from "./api";
import type { DecodedFrame } from "./twin";

export type PersonaModuleId =
  | "best_departure"
  | "hydration_tip"
  | "worker_shift"
  | "wbgt_guidance"
  | "senior_checkin"
  | "coolest_hour"
  | "cyclist_ride_window"
  | "asphalt_heat_note"
  | "rider_shift"
  | "micro_rest";

export interface PersonaConfig {
  id: Persona;
  label: string;
  icon: React.ElementType;
  blurb: string;
  accent: string;
  modules: PersonaModuleId[];
  sosHeadline: string;
  sosContacts: { primaryLabel: string; secondaryLabel?: string };
  sosPreferIndoorFirst?: boolean;
  defaults: {
    alertThresholdOffsetC: number;
    checkInIntervalMin: number;
    restIntervalMin?: number;
  };
  onboardingQuestions: { id: "classTimes" | "shift" | "caregiver"; label: string; hint: string }[];
}

export const PERSONAS: PersonaConfig[] = [
  {
    id: "student",
    label: "Student",
    icon: GraduationCap,
    blurb: "Short walks between classes, many times a day.",
    accent: "#d8c65a",
    modules: ["best_departure", "hydration_tip"],
    sosHeadline: "Head into the nearest air-conditioned building or hostel.",
    sosContacts: { primaryLabel: "Campus security / hostel warden", secondaryLabel: "Family contact" },
    sosPreferIndoorFirst: true,
    defaults: { alertThresholdOffsetC: 0, checkInIntervalMin: 60 },
    onboardingQuestions: [
      { id: "classTimes", label: "Class times (optional)", hint: "Up to 3 times today so we can pick the coolest walk window." },
    ],
  },
  {
    id: "worker",
    label: "Outdoor Worker",
    icon: HardHat,
    blurb: "Hours outside with exertion and few breaks.",
    accent: "#fb8a1f",
    modules: ["worker_shift", "wbgt_guidance"],
    sosHeadline: "Stop work immediately, step into shade, and alert your site supervisor.",
    sosContacts: { primaryLabel: "Site supervisor", secondaryLabel: "Emergency contact" },
    defaults: { alertThresholdOffsetC: 1.5, checkInIntervalMin: 45, restIntervalMin: 30 },
    onboardingQuestions: [
      { id: "shift", label: "Shift hours (optional)", hint: "Used for work/rest and hydration reminders." },
    ],
  },
  {
    id: "senior",
    label: "Senior",
    icon: HeartPulse,
    blurb: "Slower pace — heat hits harder, sooner.",
    accent: "#f472b6",
    modules: ["senior_checkin", "coolest_hour"],
    sosHeadline: "Sit down in shade right away and check in with your caregiver.",
    sosContacts: { primaryLabel: "Caregiver / family", secondaryLabel: "Doctor / neighbour" },
    defaults: { alertThresholdOffsetC: 3.0, checkInIntervalMin: 30 },
    onboardingQuestions: [
      { id: "caregiver", label: "Caregiver contact (optional)", hint: "Shown on your SOS sheet for one-tap calling." },
    ],
  },
  {
    id: "cyclist",
    label: "Cyclist",
    icon: Bike,
    blurb: "Faster trips, close to radiating asphalt.",
    accent: "#a3e635",
    modules: ["cyclist_ride_window", "asphalt_heat_note"],
    sosHeadline: "Pull over somewhere shaded before anything else.",
    sosContacts: { primaryLabel: "Emergency contact", secondaryLabel: "Riding buddy" },
    defaults: { alertThresholdOffsetC: 0.5, checkInIntervalMin: 45 },
    onboardingQuestions: [],
  },
  {
    id: "gig_worker",
    label: "Delivery Rider",
    icon: Package,
    blurb: "Full shifts outside on two wheels — pay tied to trips, not rest.",
    accent: "#dd1367",
    modules: ["rider_shift", "micro_rest"],
    sosHeadline: "Pull over somewhere shaded before anything else.",
    sosContacts: { primaryLabel: "Emergency contact", secondaryLabel: "Hub / fleet support" },
    defaults: { alertThresholdOffsetC: 2.0, checkInIntervalMin: 45, restIntervalMin: 30 },
    onboardingQuestions: [
      { id: "shift", label: "Shift hours (optional)", hint: "Manual shift tracking for rest-interval nudges." },
    ],
  },
];

export const personaOf = (id: Persona): PersonaConfig => PERSONAS.find((p) => p.id === id) ?? PERSONAS[0];

export interface DepartureAdvice {
  bestLabel: string;
  bestTempC: number;
  compareLabel: string;
  deltaC: number;
}

/**
 * Pure helper for Student "Best time to walk": finds the coolest departure in the
 * loaded 3h frames relative to a target class time (or next class time).
 */
export function bestDeparture(
  frames: (DecodedFrame | null)[],
  timelineMin: number[],
  baseIso: string,
  classTimes: string[],
): DepartureAdvice | null {
  const loaded = frames
    .map((f, i) => (f ? { f, offsetMin: timelineMin[i] ?? i * 15 } : null))
    .filter((x): x is { f: DecodedFrame; offsetMin: number } => x !== null);
  if (loaded.length < 2) return null;

  const baseMs = new Date(baseIso).getTime();
  if (!Number.isFinite(baseMs)) return null;

  // Find nearest upcoming class time within next 3h, or compare against Now/peak.
  const now = new Date(baseMs);
  let targetEntry = loaded[loaded.length - 1];
  for (const hhmm of classTimes) {
    const [hh, mm] = hhmm.split(":").map(Number);
    if (!Number.isFinite(hh) || !Number.isFinite(mm)) continue;
    const cand = new Date(now);
    cand.setHours(hh, mm, 0, 0);
    const diffMin = (cand.getTime() - baseMs) / 60_000;
    if (diffMin >= -10 && diffMin <= 180) {
      targetEntry = loaded.reduce((a, b) =>
        Math.abs(a.offsetMin - diffMin) <= Math.abs(b.offsetMin - diffMin) ? a : b,
      );
      break;
    }
  }

  const best = loaded.reduce((a, b) =>
    a.f.stats.street_mean_c <= b.f.stats.street_mean_c ? a : b,
  );
  const deltaC = targetEntry.f.stats.street_mean_c - best.f.stats.street_mean_c;
  const fmt = (offsetMin: number) =>
    new Date(baseMs + offsetMin * 60_000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

  return {
    bestLabel: fmt(best.offsetMin),
    bestTempC: best.f.stats.street_mean_c,
    compareLabel: fmt(targetEntry.offsetMin),
    deltaC: Math.round(deltaC * 10) / 10,
  };
}
