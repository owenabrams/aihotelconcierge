type CampfireDraft = { caseId: string; text: string; updatedAt: string };

const DB_NAME = "safari-campfire-drafts";
const STORE = "drafts";

function openDb(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE, { keyPath: "caseId" });
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function run<T>(mode: IDBTransactionMode, operation: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await openDb();
  return new Promise((resolve, reject) => {
    const transaction = db.transaction(STORE, mode);
    const request = operation(transaction.objectStore(STORE));
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
    transaction.oncomplete = () => db.close();
    transaction.onerror = () => { db.close(); reject(transaction.error); };
  });
}

export async function loadCampfireDraft(caseId: string): Promise<string> {
  const draft = await run<CampfireDraft | undefined>("readonly", (store) => store.get(caseId));
  return draft?.text ?? "";
}

export async function saveCampfireDraft(caseId: string, text: string): Promise<void> {
  if (!text.trim()) return clearCampfireDraft(caseId);
  await run<IDBValidKey>("readwrite", (store) => store.put({ caseId, text, updatedAt: new Date().toISOString() }));
}

export async function clearCampfireDraft(caseId: string): Promise<void> {
  await run<undefined>("readwrite", (store) => store.delete(caseId));
}
