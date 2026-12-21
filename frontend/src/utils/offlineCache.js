/**
 * Lightweight IndexedDB cache for clearly dated offline route fallback (Core Doc 03 §2).
 * Never presents cached data without its saved timestamp.
 */
const DB_NAME = "saferoute_offline_db";
const DB_VERSION = 1;
const STORE_NAME = "kv";

function openDb() {
  return new Promise((resolve, reject) => {
    if (typeof indexedDB === "undefined") {
      reject(new Error("IndexedDB unavailable"));
      return;
    }
    const req = indexedDB.open(DB_NAME, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains(STORE_NAME)) {
        db.createObjectStore(STORE_NAME);
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

export async function saveCachedComparison(result, meta = {}) {
  try {
    const db = await openDb();
    const entry = {
      result,
      meta,
      cachedAt: new Date().toISOString(),
    };
    await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_NAME, "readwrite");
      tx.objectStore(STORE_NAME).put(entry, "last_comparison");
      tx.oncomplete = resolve;
      tx.onerror = () => reject(tx.error);
    });
    db.close();
  } catch {
    // Graceful no-op if storage quota or private mode blocks IndexedDB.
  }
}

export async function loadCachedComparison() {
  try {
    const db = await openDb();
    const entry = await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_NAME, "readonly");
      const req = tx.objectStore(STORE_NAME).get("last_comparison");
      req.onsuccess = () => resolve(req.result || null);
      req.onerror = () => reject(req.error);
    });
    db.close();
    return entry;
  } catch {
    return null;
  }
}
