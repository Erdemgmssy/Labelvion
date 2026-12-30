import { describe, expect, it } from 'vitest';
import type { AiSuggestion } from '../../api/ai';
import { canApproveSuggestion, filterSuggestionsByConfidence, isSuggestionStale } from './suggestions';

function makeSuggestion(overrides: Partial<AiSuggestion> = {}): AiSuggestion {
  return {
    id: 's1',
    project_id: 'p1',
    target_type: 'asset',
    target_id: 'a1',
    target_revision: 2,
    task_type: 'object_detection',
    model_id: 'rtdetr-r18vd-int8',
    model_version: '1.0.0',
    suggested_label: 'person',
    mapped_label_id: 'lbl1',
    confidence: 0.85,
    payload: { x: 10, y: 10, width: 30, height: 40 },
    status: 'pending',
    created_at: '2026-12-30T00:00:00Z',
    ...overrides,
  };
}

describe('AI suggestion review helpers', () => {
  it('filters suggestions by minimum confidence score', () => {
    const list = [
      makeSuggestion({ id: 'a', confidence: 0.92 }),
      makeSuggestion({ id: 'b', confidence: 0.45 }),
      makeSuggestion({ id: 'c', confidence: 0.25 }),
    ];
    expect(filterSuggestionsByConfidence(list, 0.5).map((s) => s.id)).toEqual(['a']);
    expect(filterSuggestionsByConfidence(list, 0.4).map((s) => s.id)).toEqual(['a', 'b']);
  });

  it('blocks approval when suggestion is stale or unmapped', () => {
    const fresh = makeSuggestion({ target_revision: 3, mapped_label_id: 'lbl1' });
    const stale = makeSuggestion({ target_revision: 2, mapped_label_id: 'lbl1' });
    const unmapped = makeSuggestion({ target_revision: 3, mapped_label_id: null });
    expect(isSuggestionStale(fresh, 3)).toBe(false);
    expect(isSuggestionStale(stale, 3)).toBe(true);
    expect(canApproveSuggestion(fresh, 3)).toBe(true);
    expect(canApproveSuggestion(stale, 3)).toBe(false);
    expect(canApproveSuggestion(unmapped, 3)).toBe(false);
  });
});
