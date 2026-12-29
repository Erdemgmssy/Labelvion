import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../api/workspace';
import type { AnnotationContent, AnnotationSet } from '../../api/workspace';
import { initialHistory, record, redo, undo } from './history';
import { galleryRoute, parseProjectRoute } from './navigation';
import { createSaveQueue } from './saveQueue';

const pending: AnnotationContent = { annotations: [], status: 'pending', split: 'unassigned' };
const negative: AnnotationContent = { annotations: [], status: 'negative', split: 'train' };
const changed: AnnotationContent = { annotations: [{ id: 'box', label_id: 'b', x: .4, y: .1, width: 40, height: 20 }], status: 'labeled', split: 'test' };

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((a, b) => { resolve = a; reject = b; });
  return { promise, resolve, reject };
}

function makeQueue(save: (payload: AnnotationSet, signal: AbortSignal) => Promise<{ revision: number }>, revision = 2) {
  const onState = vi.fn();
  const onDraft = vi.fn();
  const onAcknowledge = vi.fn();
  const queue = createSaveQueue({ revision, debounce: 100, save, onState, onDraft, onAcknowledge });
  return { queue, onState, onDraft, onAcknowledge };
}

afterEach(() => vi.useRealTimers());

describe('revision-aware save queue', () => {
  it('debounces edits, serializes in-flight writes, and acknowledges only the newest saved generation', async () => {
    vi.useFakeTimers();
    const first = deferred<{ revision: number }>();
    const save = vi.fn().mockReturnValueOnce(first.promise).mockResolvedValueOnce({ revision: 4 });
    const { queue, onState, onDraft, onAcknowledge } = makeQueue(save);
    queue.edit(pending);
    await vi.advanceTimersByTimeAsync(90);
    queue.edit(negative);
    await vi.advanceTimersByTimeAsync(90);
    expect(save).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(10);
    expect(save.mock.calls[0][0]).toEqual({ ...negative, base_revision: 2 });
    queue.edit(changed);
    await queue.flush();
    expect(save).toHaveBeenCalledTimes(1);
    expect(onState).toHaveBeenLastCalledWith(expect.objectContaining({ phase: 'saving' }));
    first.resolve({ revision: 3 });
    await vi.advanceTimersByTimeAsync(0);
    expect(onDraft).toHaveBeenLastCalledWith(changed, 3, 3);
    expect(onAcknowledge).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(100);
    expect(save.mock.calls[1][0]).toEqual({ ...changed, base_revision: 3 });
    expect(onAcknowledge).toHaveBeenCalledExactlyOnceWith(3);
    expect(onState).toHaveBeenLastCalledWith(expect.objectContaining({ phase: 'saved', dirty: false, revision: 4 }));
    queue.dispose();
  });

  it('keeps a failed draft, never retries by timer, and stops on stale revision until explicit approval', async () => {
    vi.useFakeTimers();
    const save = vi.fn().mockRejectedValueOnce(new TypeError('network'))
      .mockRejectedValueOnce(new ApiError('revision_conflict', 409)).mockResolvedValue({ revision: 9 });
    const { queue, onState, onAcknowledge } = makeQueue(save);
    queue.edit(negative);
    await vi.advanceTimersByTimeAsync(1000);
    expect(onState).toHaveBeenLastCalledWith(expect.objectContaining({ phase: 'failed', dirty: true }));
    expect(save).toHaveBeenCalledTimes(1);
    await queue.flush();
    expect(onState).toHaveBeenLastCalledWith(expect.objectContaining({ phase: 'conflict', dirty: true }));
    queue.edit(changed);
    await vi.advanceTimersByTimeAsync(1000);
    await queue.flush();
    expect(save).toHaveBeenCalledTimes(2);
    expect(onAcknowledge).not.toHaveBeenCalled();
    await queue.keepDraft(8);
    expect(save.mock.calls[2][0]).toEqual({ ...changed, base_revision: 8 });
    expect(onAcknowledge).toHaveBeenCalledExactlyOnceWith(2);
  });

  it('requires an explicit resolution for a recovered stale draft and never writes when choosing server', async () => {
    const save = vi.fn().mockResolvedValue({ revision: 6 });
    const { queue, onState, onDraft } = makeQueue(save, 5);
    queue.recover(changed, 3);
    await queue.flush();
    expect(onDraft).toHaveBeenLastCalledWith(changed, 1, 3);
    expect(onState).toHaveBeenLastCalledWith(expect.objectContaining({ phase: 'conflict', dirty: true }));
    queue.useServer(5);
    expect(onState).toHaveBeenLastCalledWith(expect.objectContaining({ phase: 'unchanged', dirty: false }));
    expect(save).not.toHaveBeenCalled();
    queue.recover(negative, 5);
    await queue.flush();
    expect(save.mock.calls[0][0]).toEqual({ ...negative, base_revision: 5 });
  });

  it('aborts and ignores an old image response after navigation, keeping its draft', async () => {
    const request = deferred<{ revision: number }>();
    const save = vi.fn().mockReturnValue(request.promise);
    const { queue, onState, onAcknowledge } = makeQueue(save);
    queue.edit(changed);
    const inFlight = queue.flush();
    queue.dispose();
    expect(save.mock.calls[0][1].aborted).toBe(true);
    request.resolve({ revision: 3 });
    await inFlight;
    expect(onAcknowledge).not.toHaveBeenCalled();
    expect(onState).toHaveBeenLastCalledWith(expect.objectContaining({ phase: 'saving', revision: 2 }));
  });
});

describe('image-local history and gallery route', () => {
  it('undoes and redoes whole edits and keeps a separate bounded history', () => {
    const add = record(initialHistory(pending), changed);
    const moved = record(add, { ...changed, annotations: [{ ...changed.annotations[0], x: 19 }] });
    const latest = record(moved, negative);
    expect(undo(latest).current.annotations[0].x).toBe(19);
    expect(undo(undo(latest)).current).toEqual(changed);
    expect(redo(undo(latest)).current).toEqual(negative);
    expect(undo(initialHistory(negative)).current).toEqual(negative);
    let long = initialHistory(pending);
    for (let i = 0; i < 90; i++) long = record(long, negative);
    expect(long.past.length).toBe(55);
  });

  it('preserves the correct project, image, filter and originating page', () => {
    const project = 'a'.repeat(32);
    const image = 'b'.repeat(32);
    const context = { status: 'pending', split: 'test', page: 3 };
    expect(parseProjectRoute(galleryRoute(project, context, image))).toEqual({ projectId: project, assetId: image, context });
    expect(parseProjectRoute(galleryRoute(project, context))).toEqual({ projectId: project, assetId: undefined, context });
    expect(parseProjectRoute(`#/projects/${project}?split=oops&page=-2`).context).toEqual({ status: '', split: '', page: 1 });
  });
});
