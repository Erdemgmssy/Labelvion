import { describe, expect, it } from 'vitest';
import { messages, resolveLocale } from './messages';

describe('locale resolution', () => {
  it('prefers a supported saved preference', () => {
    expect(resolveLocale('en', 'tr-TR')).toBe('en');
  });

  it('uses Turkish browser preferences or falls back to English', () => {
    expect(resolveLocale('unknown', 'tr-TR')).toBe('tr');
    expect(resolveLocale(null, 'de-DE')).toBe('en');
  });

  it('provides the same message keys in both languages', () => {
    expect(Object.keys(messages.tr).sort()).toEqual(Object.keys(messages.en).sort());
  });
});
