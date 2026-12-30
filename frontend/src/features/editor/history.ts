import type { AnnotationContent } from '../../api/workspace';

const MAX_HISTORY = 55;

export interface History<T = AnnotationContent> {
  current: T;
  past: T[];
  future: T[];
}

export function initialHistory<T = AnnotationContent>(current: T): History<T> {
  return { current, past: [], future: [] };
}

export function record<T = AnnotationContent>(history: History<T>, next: T): History<T> {
  return { current: next, past: [...history.past.slice(1 - MAX_HISTORY), history.current], future: [] };
}

export function undo<T = AnnotationContent>(history: History<T>): History<T> {
  const previous = history.past.at(-1);
  return previous ? { current: previous, past: history.past.slice(0, -1), future: [history.current, ...history.future] } : history;
}

export function redo<T = AnnotationContent>(history: History<T>): History<T> {
  const [next, ...future] = history.future;
  return next ? { current: next, past: [...history.past, history.current], future } : history;
}
