import { describe, expect, it } from 'vitest';
import { resolveTheme } from './theme';

describe('theme preference resolution', () => {
  it('uses stored theme preference when valid', () => {
    expect(resolveTheme('dark', false)).toBe('dark');
    expect(resolveTheme('light', true)).toBe('light');
  });

  it('falls back to system preference when unset or invalid', () => {
    expect(resolveTheme(null, true)).toBe('dark');
    expect(resolveTheme(null, false)).toBe('light');
    expect(resolveTheme('sepia', true)).toBe('dark');
  });
});
