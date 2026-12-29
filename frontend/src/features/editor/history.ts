import type { AnnotationContent } from '../../api/workspace';

const MAX_HISTORY = 55;

export interface History {
  current: AnnotationContent;
  past: AnnotationContent[];
  future: AnnotationContent[];
}

export function initialHistory(current: AnnotationContent): History {
  return { current, past: [], future: [] };
}

export function record(history: History, next: AnnotationContent): History {
  return { current: next, past: [...history.past.slice(1 - MAX_HISTORY), history.current], future: [] };
}

export function undo(history: History): History {
  const previous = history.past.at(-1);
  return previous ? { current: previous, past: history.past.slice(0, -1), future: [history.current, ...history.future] } : history;
}

export function redo(history: History): History {
  const [next, ...future] = history.future;
  return next ? { current: next, past: [...history.past, history.current], future } : history;
}
