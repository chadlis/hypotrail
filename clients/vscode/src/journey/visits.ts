import { studyKey, type ThemeStore } from "./controller";

type VisitSurface = "webview" | "chat";

function key(study: string, surface: VisitSurface): string {
  return surface === "chat" ? `hypotrail.visit.chat.${studyKey(study)}` : `hypotrail.visit.${studyKey(study)}`;
}

export function isVisitSequence(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

export function changesAfterVisit(changes: unknown, sequence: number): unknown[] | undefined {
  if (!Array.isArray(changes)) return undefined;
  const recent: unknown[] = [];
  for (const change of changes) {
    const position: unknown = change?.write_sequence;
    if (!isVisitSequence(position)) return undefined;
    if (position > sequence) recent.push(change);
  }
  return recent;
}

export function previousDaySequence(
  store: ThemeStore | undefined, study: string, current: unknown, now = new Date(), surface: VisitSurface = "webview",
): number | undefined {
  const kept = store?.get(key(study, surface)) as { day?: unknown; sequence?: unknown } | undefined;
  const sequence = kept?.sequence;
  if (typeof kept?.day === "string" && kept.day !== now.toDateString()
      && isVisitSequence(sequence) && isVisitSequence(current) && sequence <= current) return sequence;
  return undefined;
}

export async function rememberVisit(
  store: ThemeStore | undefined, study: string, sequence: number, now = new Date(), surface: VisitSurface = "webview",
): Promise<void> {
  if (isVisitSequence(sequence)) await store?.update(key(study, surface), { day: now.toDateString(), sequence });
}
