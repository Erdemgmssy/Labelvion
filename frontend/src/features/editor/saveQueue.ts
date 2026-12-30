import { ApiError, errorCode } from '../../api/workspace';
import type { AnnotationContent } from '../../api/workspace';

export type SavePhase = 'unchanged' | 'waiting' | 'saving' | 'saved' | 'failed' | 'conflict';
export interface SaveState { phase: SavePhase; revision: number; dirty: boolean; error?: string }

interface QueueOptions<T extends object = AnnotationContent> {
  revision: number;
  debounce?: number;
  save: (payload: T & { base_revision: number }, signal: AbortSignal) => Promise<{ revision: number }>;
  onState: (state: SaveState) => void;
  onDraft: (content: T, generation: number, revision: number) => void;
  onAcknowledge: (generation: number) => void;
}

export function createSaveQueue<T extends object = AnnotationContent>(options: QueueOptions<T>) {
  let revision = options.revision;
  let generation = 0;
  let current: T | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let active: AbortController | undefined;
  let phase: SavePhase = 'unchanged';
  let disposed = false;

  function publish(next: SavePhase, error?: string) {
    phase = next;
    options.onState({ phase, revision, dirty: current !== undefined, error });
  }

  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(() => { void flush(); }, options.debounce ?? 700);
    publish('waiting');
  }

  async function flush() {
    clearTimeout(timer);
    if (!current || active || disposed || phase === 'conflict') return;
    const request = new AbortController();
    const sentGeneration = generation;
    const snapshot = current;
    active = request;
    publish('saving');
    try {
      const confirmed = await options.save({ ...snapshot, base_revision: revision }, request.signal);
      if (disposed) return;
      revision = confirmed.revision;
      if (sentGeneration === generation) {
        current = undefined;
        options.onAcknowledge(sentGeneration);
        publish('saved');
      } else if (current) {
        options.onDraft(current, generation, revision);
        schedule();
      }
    } catch (failure) {
      if (disposed) return;
      if (failure instanceof ApiError && failure.status === 409 && failure.code === 'revision_conflict') {
        publish('conflict', failure.code);
      } else {
        publish('failed', errorCode(failure));
      }
    } finally {
      if (active === request) active = undefined;
    }
  }

  return {
    edit(content: T) {
      current = content;
      generation += 1;
      options.onDraft(content, generation, revision);
      if (active) publish('saving');
      else if (phase === 'conflict') publish('conflict', 'revision_conflict');
      else if (phase !== 'failed') schedule();
    },
    recover(content: T, base: number) {
      const diverged = base !== revision;
      revision = base;
      current = content;
      generation += 1;
      options.onDraft(content, generation, revision);
      if (diverged) publish('conflict', 'revision_conflict');
      else schedule();
    },
    useServer(serverRevision: number) {
      clearTimeout(timer);
      options.onAcknowledge(generation);
      current = undefined;
      revision = serverRevision;
      publish('unchanged');
    },
    keepDraft(serverRevision: number) {
      if (!current || phase !== 'conflict') return;
      revision = serverRevision;
      options.onDraft(current, generation, revision);
      publish('waiting');
      return flush();
    },
    flush,
    dispose() {
      disposed = true;
      clearTimeout(timer);
      active?.abort();
    },
  };
}
