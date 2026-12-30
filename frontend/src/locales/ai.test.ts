import { describe, expect, it } from 'vitest';
import { aiMessages, formatBytesMb } from './ai';

describe('ai locales', () => {
  it('keeps English and Turkish keys identical including error dictionaries', () => {
    expect(Object.keys(aiMessages.tr).sort()).toEqual(Object.keys(aiMessages.en).sort());
    expect(Object.keys(aiMessages.tr.errors).sort()).toEqual(Object.keys(aiMessages.en.errors).sort());
  });

  it('formats byte sizes in megabytes', () => {
    expect(formatBytesMb(10 * 1024 * 1024)).toBe('10.0');
  });
});
