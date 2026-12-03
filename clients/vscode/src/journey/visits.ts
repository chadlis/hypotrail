import { studyKey, type ThemeStore } from "./controller";

const key = (study: string) => `hypotrail.visit.${studyKey(study)}`;

export function previousDaySequence(store: ThemeStore | undefined, study: string, current: unknown, now = new Date()): number | undefined {
  const kept = store?.get(key(study)) as { day?: unknown; sequence?: unknown } | undefined;
  const sequence = kept?.sequence;
  if (typeof kept?.day === "string" && kept.day !== now.toDateString()
      && typeof sequence === "number" && Number.isSafeInteger(sequence) && sequence >= 0
      && typeof current === "number" && sequence <= current) return sequence;
  return undefined;
}

export async function rememberVisit(store: ThemeStore | undefined, study: string, sequence: number, now = new Date()): Promise<void> {
  await store?.update(key(study), { day: now.toDateString(), sequence });
}
