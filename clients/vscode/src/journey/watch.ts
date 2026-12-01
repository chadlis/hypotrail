// Change detection without a daemon, ported from the companion's lib/watch.js: watch the Study's write journal and call
// `onChange` once per burst of writes. Every write appends entries to `write_journal/` (`hypotrail.core.write_journal`), so a
// new entry is the one mark of a new Write sequence. The folder is watched, not the files, because an entry is published by a
// rename; a Study whose journal folder does not exist yet is watched at its root until the folder appears. No polling.
import * as fs from "node:fs";
import * as path from "node:path";

export const JOURNAL_FOLDER = "write_journal";
export const DEBOUNCE_MS = 250;

type Watcher = { close(): void; on?(event: "error", listener: (error: Error) => void): unknown };
type WatchFunction = (folder: string, options: { persistent: boolean }, listener: (event: string, filename: string | Buffer | null) => void) => Watcher;

export type StudyWatch = { trigger(event: string, filename: string | null): void; dispose(): void };

export function watchStudy(
  study: string,
  onChange: () => void,
  { watch = fs.watch as unknown as WatchFunction, debounceMs = DEBOUNCE_MS, onError }: { watch?: WatchFunction; debounceMs?: number; onError?: (error: unknown) => void } = {},
): StudyWatch {
  let timer: ReturnType<typeof setTimeout> | null = null;
  let closed = false;
  let journal: Watcher | null = null;
  let rootWatch: Watcher | null = null;

  const fire = (): void => {
    timer = null;
    if (!closed) onChange();
  };
  const changed = (): void => {
    if (closed) return;
    if (timer) clearTimeout(timer);
    timer = setTimeout(fire, debounceMs);
  };
  // An entry is `<n>.json`; a temporary name of a publish starts with a dot. Some platforms report no name: refresh anyway.
  const onJournal = (_event: string, filename: string | Buffer | null): void => {
    const name = filename === null ? "" : String(filename);
    if (name && (!name.endsWith(".json") || name.startsWith("."))) return;
    changed();
  };

  function open(folder: string, listener: (event: string, filename: string | Buffer | null) => void, lost: () => void): Watcher | null {
    try {
      const watcher = watch(folder, { persistent: false }, listener);
      watcher.on?.("error", (error) => {
        onError?.(error);
        lost();
      });
      return watcher;
    } catch (error) {
      onError?.(error);
      return null;
    }
  }

  function openJournal(): boolean {
    if (journal || closed) return journal !== null;
    const folder = path.join(study, JOURNAL_FOLDER);
    if (!fs.existsSync(folder)) return false;
    journal = open(folder, onJournal, lostJournal);
    return journal !== null;
  }

  // Until the journal folder exists, the Study's root is watched for it.
  function watchRoot(): void {
    if (closed || rootWatch) return;
    const followJournal = (): void => {
      if (!openJournal()) return;
      rootWatch?.close();
      rootWatch = null;
      changed();
    };
    rootWatch = open(study, (_event, filename) => {
      if (filename === null || String(filename) === JOURNAL_FOLDER) followJournal();
    }, () => {
      rootWatch?.close();
      rootWatch = null;
    });
    // The writer may have created the directory before the root watcher was installed.
    followJournal();
  }

  // A journal watch that fails (its folder removed, the platform's error) is closed and the root is watched again.
  function lostJournal(): void {
    journal?.close();
    journal = null;
    if (!openJournal()) watchRoot();
  }

  if (!openJournal()) watchRoot();

  return {
    trigger: (event, filename) => onJournal(event, filename),
    dispose(): void {
      closed = true;
      if (timer) clearTimeout(timer);
      journal?.close();
      rootWatch?.close();
    },
  };
}
