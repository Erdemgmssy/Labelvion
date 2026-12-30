import type { AiSuggestion } from '../../api/ai';

export function filterSuggestionsByConfidence(suggestions: AiSuggestion[], minConfidence: number): AiSuggestion[] {
  return suggestions.filter((item) => item.confidence >= minConfidence);
}

export function isSuggestionStale(suggestion: AiSuggestion, currentRevision: number): boolean {
  return suggestion.target_revision !== currentRevision;
}

export function canApproveSuggestion(suggestion: AiSuggestion, currentRevision: number): boolean {
  return suggestion.status === 'pending' && Boolean(suggestion.mapped_label_id) && !isSuggestionStale(suggestion, currentRevision);
}
