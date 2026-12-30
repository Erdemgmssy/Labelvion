import type { TextSpan } from '../../api/workspace';

export interface TextSegment {
  start: number;
  end: number;
  text: string;
  spans: TextSpan[];
  endingSpans: TextSpan[];
}

export function codePointLength(text: string): number {
  let count = 0;
  for (let i = 0; i < text.length; i += 1) {
    const code = text.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff && i + 1 < text.length) {
      const next = text.charCodeAt(i + 1);
      if (next >= 0xdc00 && next <= 0xdfff) i += 1;
    }
    count += 1;
  }
  return count;
}

export function utf16ToCodePointOffset(text: string, utf16Offset: number): number {
  const clamped = Math.max(0, Math.min(text.length, utf16Offset));
  let cp = 0;
  let i = 0;
  while (i < clamped) {
    const code = text.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff && i + 1 < text.length) {
      const next = text.charCodeAt(i + 1);
      if (next >= 0xdc00 && next <= 0xdfff) {
        if (i + 1 >= clamped) {
          // Selection landed between high and low surrogate: snap after the pair.
          cp += 1;
          break;
        }
        i += 2;
        cp += 1;
        continue;
      }
    }
    i += 1;
    cp += 1;
  }
  return cp;
}

export function codePointToUtf16Offset(text: string, cpOffset: number): number {
  if (cpOffset <= 0) return 0;
  let cp = 0;
  let i = 0;
  while (i < text.length && cp < cpOffset) {
    const code = text.charCodeAt(i);
    if (code >= 0xd800 && code <= 0xdbff && i + 1 < text.length) {
      const next = text.charCodeAt(i + 1);
      if (next >= 0xdc00 && next <= 0xdfff) {
        i += 2;
        cp += 1;
        continue;
      }
    }
    i += 1;
    cp += 1;
  }
  return i;
}

export function sliceCodePoints(text: string, start: number, end: number): string {
  const s = codePointToUtf16Offset(text, Math.max(0, start));
  const e = codePointToUtf16Offset(text, Math.max(start, end));
  return text.slice(s, e);
}

export function buildSegments(text: string, spans: TextSpan[]): TextSegment[] {
  const total = codePointLength(text);
  if (total === 0) return [];
  const valid = spans
    .filter((span) => span.start >= 0 && span.end > span.start && span.end <= total)
    .sort((a, b) => a.start - b.start || a.end - b.end || a.id.localeCompare(b.id));

  const points = new Set<number>([0, total]);
  for (const span of valid) {
    points.add(span.start);
    points.add(span.end);
  }
  const boundaries = Array.from(points).sort((a, b) => a - b);
  const segments: TextSegment[] = [];
  for (let i = 0; i < boundaries.length - 1; i += 1) {
    const start = boundaries[i];
    const end = boundaries[i + 1];
    if (end <= start) continue;
    const active = valid.filter((span) => span.start <= start && span.end >= end);
    const ending = active.filter((span) => span.end === end);
    segments.push({ start, end, text: sliceCodePoints(text, start, end), spans: active, endingSpans: ending });
  }
  return segments;
}

export function selectionToCodePointRange(container: HTMLElement, selection: Selection | null): [number, number] | null {
  if (!selection || selection.rangeCount === 0 || selection.isCollapsed) return null;
  const range = selection.getRangeAt(0);
  if (!container.contains(range.startContainer) || !container.contains(range.endContainer)) return null;

  const resolveEndpoint = (node: Node, offset: number, preferEnd: boolean): number | null => {
    const element = node.nodeType === Node.TEXT_NODE ? node.parentElement : node instanceof HTMLElement ? node : null;
    if (!element) return null;
    const segEl = element.closest<HTMLElement>('[data-cp-start]');
    if (!segEl || !container.contains(segEl)) return null;
    const segStart = Number(segEl.dataset.cpStart);
    const segEnd = Number(segEl.dataset.cpEnd);
    if (!Number.isInteger(segStart) || !Number.isInteger(segEnd)) return null;
    if (node.nodeType === Node.TEXT_NODE) {
      if (element.closest('[data-non-text="true"]')) return preferEnd ? segEnd : segStart;
      return segStart + utf16ToCodePointOffset(node.textContent ?? '', offset);
    }
    return offset === 0 ? segStart : segEnd;
  };

  const start = resolveEndpoint(range.startContainer, range.startOffset, false);
  const end = resolveEndpoint(range.endContainer, range.endOffset, true);
  if (start === null || end === null || end <= start) return null;
  return [start, end];
}
