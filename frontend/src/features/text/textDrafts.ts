import type { TextAnnotationContent } from '../../api/workspace';

export interface TextDraft {
  editId: string;
  projectId: string;
  textId: string;
  generation: number;
  version: string;
  baseRevision: number;
  updatedAt: number;
  content: TextAnnotationContent;
}

let opening: Promise<IDBDatabase> | undefined;

function openTextDrafts(): Promise<IDBDatabase> {
  if (!opening) {
    opening = new Promise<IDBDatabase>((resolve, reject) => {
      const request = indexedDB.open('openlabel-text-editor', 1);
      request.onupgradeneeded = () => {
        const drafts = request.result.createObjectStore('drafts', { keyPath: 'editId' });
        drafts.createIndex('text', ['projectId', 'textId']);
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
  const db = await openTextDrafts();
  return new Promise((resolve, reject) => {
    const transaction = db.transaction('drafts', mode);
    const request = useStore(transaction.objectStore('drafts'));
    transaction.oncomplete = () => resolve(request?.result);
    transaction.onabort = () => reject(transaction.error ?? new Error('Draft transaction aborted.'));
    transaction.onerror = () => reject(transaction.error ?? new Error('Draft transaction failed.'));
  });
}

export async function listTextDrafts(projectId: string, textId: string): Promise<TextDraft[]> {
  const drafts = await transact<TextDraft[]>('readonly', (store) => store.index('text').getAll([projectId, textId]));
  return (drafts ?? []).sort((a, b) => b.updatedAt - a.updatedAt);
}

export async function putTextDraft(draft: TextDraft): Promise<void> {
  await transact('readwrite', (store) => store.put(draft));
}

export async function deleteTextDraftVersion(editId: string, version: string): Promise<void> {
  await transact('readwrite', (store) => {
    const request = store.get(editId);
    request.onsuccess = () => {
      if ((request.result as TextDraft | undefined)?.version === version) store.delete(editId);
    };
  });
}
