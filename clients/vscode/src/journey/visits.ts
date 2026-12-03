import { studyKey, type ThemeStore } from "./controller";

type VisitSurface = "panel" | "chat";

function key(study: string, surface: VisitSurface): string {
  return surface === "chat" ? `hypotrail.visit.chat.${studyKey(study)}` : `hypotrail.visit.${studyKey(study)}`;
}

export function previousDaySequence(
  store: ThemeStore | undefined, study: string, current: unknown, now = new Date(), surface: VisitSurface = "panel",
): number | undefined {
  const kept = store?.get(key(study, surface)) as { day?: unknown; sequence?: unknown } | undefined;
  const sequence = kept?.sequence;
  if (typeof kept?.day === "string" && kept.day !== now.toDateString()
      && typeof sequence === "number" && Number.isSafeInteger(sequence) && sequence >= 0
      && typeof current === "number" && sequence <= current) return sequence;
  return undefined;
}

export async function rememberVisit(
  store: ThemeStore | undefined, study: string, sequence: number, now = new Date(), surface: VisitSurface = "panel",
): Promise<void> {
  await store?.update(key(study, surface), { day: now.toDateString(), sequence });
}
