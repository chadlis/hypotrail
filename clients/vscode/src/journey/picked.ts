// The value the chat picked at the waiting choice, handed to the panel in memory. Spec v2 §4.1: "A pick records
// nothing: the guide reads the pause again with the picked value", so the Study holds no proposal for the panel to read.
// The read tool keeps the pick with the Study and the Write sequence of its read; the panel passes it on its next read
// of the same Write sequence, and forgets it once the Study moves on or the CLI refuses it.
import * as path from "node:path";

type Pick = { study: string; writeSequence: number; value: string };

let picked: Pick | undefined;
const listeners = new Set<(study: string) => void>();

export function keepPick(study: string, writeSequence: number, value: string): void {
  picked = { study: path.resolve(study), writeSequence, value };
  for (const listener of [...listeners]) listener(picked.study);
}

// The value picked in `study` at `writeSequence`, if the last pick was made there.
export function pickAt(study: string, writeSequence: unknown): string | undefined {
  return picked && picked.study === path.resolve(study) && picked.writeSequence === writeSequence ? picked.value : undefined;
}

export function forgetPick(study: string): void {
  if (picked?.study === path.resolve(study)) picked = undefined;
}

// Calls `onPick` after each pick kept for `study`.
export function watchPicks(study: string, onPick: () => void): { dispose(): void } {
  const folder = path.resolve(study);
  const listener = (picks: string) => {
    if (picks === folder) onPick();
  };
  listeners.add(listener);
  return { dispose: () => void listeners.delete(listener) };
}
