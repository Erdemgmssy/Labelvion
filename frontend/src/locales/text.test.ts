import { describe, expect, it } from 'vitest';
import { datasetMessages } from './dataset';
import { editorMessages } from './editor';
import { messages } from './messages';
import { displayLabelName, textMessages } from './text';

describe('text localization and sentiment template display', () => {
  it('provides matching keys in English and Turkish', () => {
    expect(Object.keys(textMessages.tr).sort()).toEqual(Object.keys(textMessages.en).sort());
  });

  it('displays Turkish equivalents for default sentiment classes without altering custom or vision classes', () => {
    expect(displayLabelName('Positive', 'tr', 'sentiment_analysis')).toBe('Olumlu (Positive)');
    expect(displayLabelName('Negative', 'tr', 'sentiment_analysis')).toBe('Olumsuz (Negative)');
    expect(displayLabelName('Neutral', 'tr', 'sentiment_analysis')).toBe('Nötr (Neutral)');
    expect(displayLabelName('Positive', 'en', 'sentiment_analysis')).toBe('Positive');
    expect(displayLabelName('Çok Olumlu', 'tr', 'sentiment_analysis')).toBe('Çok Olumlu');
    expect(displayLabelName('Positive', 'tr', null)).toBe('Positive');
  });

  it('avoids image-only wording in shared split, quality, export, and text editor strings', () => {
    for (const locale of ['en', 'tr'] as const) {
      expect(datasetMessages[locale].textItem.length).toBeGreaterThan(0);
      expect(editorMessages[locale].textState).not.toMatch(/image|görüntü/i);
      for (const value of [
        datasetMessages[locale].settingsHint,
        datasetMessages[locale].eligible,
        datasetMessages[locale].excludedPending,
        datasetMessages[locale].issue.empty_train,
        datasetMessages[locale].issue.empty_val,
        messages[locale].errors.split_too_small,
      ]) {
        expect(value).not.toMatch(/\bimage|\bgörüntü/i);
      }
    }
  });
});
