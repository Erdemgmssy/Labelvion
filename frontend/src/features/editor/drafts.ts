import type { AnnotationContent } from '../../api/workspace';

export interface Draft {
  editId: string;
  projectId: string;
  assetId: string;
  generation: number;
  version: string;
  baseRevision: number;
  updatedAt: number;
  content: AnnotationContent;
}

let opening: Promise<IDBDatabase> | undefined;

function openDrafts(): Promise<IDBDatabase> {
  if (!opening) {
    opening = new Promise<IDBDatabase>((resolve, reject) => {
      const request = indexedDB.open('openlabel-editor', 1);
      request.onupgradeneeded = () => {
        const drafts = request.result.createObjectStore('drafts', { keyPath: 'editId' });
        drafts.createIndex('asset', ['projectId', 'assetId']);
      };
      request.onerror = () => reject(request.error);
      request.onblocked = () => reject(new Error('Draft storage is blocked.'));
      request.onsuccess = () => {
        const db = request.result;
        db.onversionchange = () => { db.close(); opening = undefined; };
        resolve(db);
      };
    }).catch((error: unknown) => { opening = undefined; throw error; });
  }
  return opening;
}

async function transact<T>(mode: IDBTransactionMode, useStore: (store: IDBObjectStore) => IDBRequest<T> | void): Promise<T | undefined> {
  const db = await openDrafts();
  return new Promise((resolve, reject) => {
    const transaction = db.transaction('drafts', mode);
    const request = useStore(transaction.objectStore('drafts'));
    transaction.oncomplete = () => resolve(request?.result);
    transaction.onabort = () => reject(transaction.error ?? new Error('Draft transaction aborted.'));
    transaction.onerror = () => reject(transaction.error ?? new Error('Draft transaction failed.'));
  });
}

export async function listDrafts(projectId: string, assetId: string): Promise<Draft[]> {
  const drafts = await transact<Draft[]>('readonly', (store) => store.index('asset').getAll([projectId, assetId]));
  return (drafts ?? []).sort((a, b) => b.updatedAt - a.updatedAt);
}

export async function putDraft(draft: Draft): Promise<void> {
  await transact('readwrite', (store) => store.put(draft));
}

export async function deleteDraftVersion(editId: string, version: string): Promise<void> {
  await transact('readwrite', (store) => {
    const request = store.get(editId);
    request.onsuccess = () => {
      if ((request.result as Draft | undefined)?.version === version) store.delete(editId);
    };
  });
}
