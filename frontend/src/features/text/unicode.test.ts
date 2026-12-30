import { describe, expect, it } from 'vitest';
import {
  buildSegments, codePointLength, codePointToUtf16Offset, sliceCodePoints, utf16ToCodePointOffset,
} from './unicode';

describe('canonical Unicode code-point span offsets', () => {
  it('matches Python code-point indexing for Turkish, emojis, ZWJ, combining marks and newlines', () => {
    // '🌱' = 1 code point (2 UTF-16 units); 'e\u0301' = 2 code points (2 UTF-16 units)
    const sample = 'İstanbul 🌱\ncafe\u0301 👨‍👩‍👧‍👦 bitti';
    const expectedCodePoints = Array.from(sample);
    expect(codePointLength(sample)).toBe(expectedCodePoints.length);

    // Every code-point boundary round-trips cleanly through UTF-16 offset conversion.
    for (let cp = 0; cp <= expectedCodePoints.length; cp += 1) {
      const u16 = codePointToUtf16Offset(sample, cp);
      expect(utf16ToCodePointOffset(sample, u16)).toBe(cp);
    }

    // Slice after astral emoji '🌱' (index 9) and newline (index 10):
    expect(sliceCodePoints(sample, 0, 8)).toBe('İstanbul');
    expect(sliceCodePoints(sample, 9, 10)).toBe('🌱');
    expect(sliceCodePoints(sample, 11, 16)).toBe('cafe\u0301');
    // Final word 'bitti' after multi-codepoint ZWJ family emoji:
    const bittiStart = expectedCodePoints.length - 5;
    expect(sliceCodePoints(sample, bittiStart, expectedCodePoints.length)).toBe('bitti');
  });

  it('builds exact non-overlapping visual segments including overlapping and adjacent spans', () => {
    const text = 'Ankara 🌱 Türkiye';
    const total = codePointLength(text);
    const spans = [
      { id: 's1', label_id: 'loc', start: 0, end: 6 },       // 'Ankara'
      { id: 's2', label_id: 'geo', start: 9, end: total },   // 'Türkiye'
      { id: 's3', label_id: 'all', start: 4, end: 11 },      // overlaps both + emoji
    ];
    const segments = buildSegments(text, spans);
    expect(segments.map((s) => s.text).join('')).toBe(text);
    expect(segments[0]).toMatchObject({ start: 0, end: 4, text: 'Anka' });
    expect(segments[0].spans.map((s) => s.id)).toEqual(['s1']);
    const overlapSeg = segments.find((s) => s.start === 4 && s.end === 6);
    expect(overlapSeg?.spans.map((s) => s.id)).toEqual(['s1', 's3']);
    const endOfS2 = segments.find((s) => s.end === total);
    expect(endOfS2?.endingSpans.map((s) => s.id)).toEqual(['s2']);
  });
});
