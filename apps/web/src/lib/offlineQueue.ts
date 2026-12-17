/** Offline-tolerant action queue for the driver app (IndexedDB, survives reloads).
 * Each action carries a client-generated id; the server treats replays idempotently (client_id on incidents,
 * inspections and fuel; milestone/POD endpoints ignore already-applied states), so retries cannot duplicate work. */
import { api, ApiError } from "./api";

export type QueuedAction = { id: string; label: string; path: string; body?: any; files?: { field: string; name: string; blob: Blob }[]; fields?: Record<string, string>; createdAt: number; lastError?: string };

const DB = "roados-driver";
const STORE = "queue";
function db(): Promise<IDBDatabase> {
  return new Promise((res, rej) => {
    const r = indexedDB.open(DB, 1);
    r.onupgradeneeded = () => r.result.createObjectStore(STORE, { keyPath: "id" });
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
}
async function tx<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const d = await db();
  return new Promise((res, rej) => {
    const r = fn(d.transaction(STORE, mode).objectStore(STORE));
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
}
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((l) => l());
export const onQueueChange = (l: () => void) => { listeners.add(l); return () => listeners.delete(l); };
export const pending = () => tx<QueuedAction[]>("readonly", (s) => s.getAll() as IDBRequest<QueuedAction[]>);

async function send(a: QueuedAction) {
  if (a.files || a.fields) {
    const f = new FormData();
    Object.entries(a.fields ?? {}).forEach(([k, v]) => f.append(k, v));
    (a.files ?? []).forEach((x) => f.append(x.field, x.blob, x.name));
    return api(a.path, { method: "POST", form: f });
  }
  return api(a.path, { method: "POST", body: a.body ?? {} });
}

/** Try immediately; if the network is unavailable, keep the action queued for later replay. */
export async function perform(a: Omit<QueuedAction, "createdAt">): Promise<{ queued: boolean; result?: any }> {
  const action = { ...a, createdAt: Date.now() };
  if (navigator.onLine) {
    try {
      return { queued: false, result: await send(action) };
    } catch (e) {
      if (e instanceof ApiError) throw e; // the server answered: a real error, not connectivity
    }
  }
  await tx("readwrite", (s) => s.put(action));
  notify();
  return { queued: true };
}

let flushing = false;
export async function flush(): Promise<number> {
  if (flushing || !navigator.onLine) return 0;
  flushing = true;
  let done = 0;
  try {
    for (const a of (await pending()).sort((x, y) => x.createdAt - y.createdAt)) {
      try {
        await send(a);
        await tx("readwrite", (s) => s.delete(a.id));
        done++;
      } catch (e) {
        if (e instanceof ApiError && e.status < 500 && e.status !== 429) {
          // conflict/validation: the action is no longer applicable (e.g. already applied) - drop it, keep a trace
          await tx("readwrite", (s) => s.delete(a.id));
          console.warn("Dropped queued action", a.label, e.message);
          done++;
        } else {
          await tx("readwrite", (s) => s.put({ ...a, lastError: String((e as Error).message) }));
          break;
        }
      }
    }
  } finally {
    flushing = false;
    notify();
  }
  return done;
}

if (typeof window !== "undefined") {
  window.addEventListener("online", () => void flush());
  setInterval(() => void flush(), 15000);
}
