import { useCallback, useEffect, useState } from 'react';
import {
  approveSuggestions,
  listAiModels,
  listSuggestions,
  predictSingle,
  rejectSuggestions,
  updateSuggestion,
} from '../../api/ai';
import type { AiModelEntry, AiSuggestion, AiTaskType } from '../../api/ai';
import { ApiError } from '../../api/workspace';
import type { Label } from '../../api/workspace';
import { aiErrorText, aiMessages } from '../../locales/ai';
import type { Locale, Messages } from '../../locales/messages';
import { canApproveSuggestion, filterSuggestionsByConfidence, isSuggestionStale } from './suggestions';
import './ai.css';

interface AiAssistPanelProps {
  projectId: string;
  targetType: 'asset' | 'text';
  targetId: string;
  currentRevision: number;
  allowedTasks: AiTaskType[];
  classes: Label[];
  locale: Locale;
  text: Messages;
  aiPromptActive?: boolean;
  onToggleAiPrompt?: (active: boolean) => void;
  promptTrigger?: { point?: [number, number]; box?: [number, number, number, number]; serial: number } | null;
  onSuggestionsChange?: (suggestions: AiSuggestion[]) => void;
  onApproved: (saved: Record<string, unknown>, newRevision: number) => void;
}

export function AiAssistPanel({
  projectId,
  targetType,
  targetId,
  currentRevision,
  allowedTasks,
  classes,
  locale,
  text,
  aiPromptActive = false,
  onToggleAiPrompt,
  promptTrigger,
  onSuggestionsChange,
  onApproved,
}: AiAssistPanelProps) {
  const t = aiMessages[locale];
  const [models, setModels] = useState<AiModelEntry[]>([]);
  const [selectedModelId, setSelectedModelId] = useState('');
  const [threshold, setThreshold] = useState(0.35);
  const [minFilter, setMinFilter] = useState(0);
  const [suggestions, setSuggestions] = useState<AiSuggestion[]>([]);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [running, setRunning] = useState(false);
  const [busyAction, setBusyAction] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState<Record<string, number>>({});
  const [lastInfo, setLastInfo] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const showError = useCallback((err: unknown) => {
    if (err instanceof ApiError) {
      setError(aiErrorText(locale, err.code) ?? text.errors[err.code as keyof Messages['errors']] ?? err.code);
    } else if (err instanceof Error) {
      setError(err.message);
    } else {
      setError(text.errors.request_failed);
    }
  }, [locale, text.errors]);

  const loadModels = useCallback(async () => {
    try {
      const all = await listAiModels();
      const matching = all.filter(
        (m) => m.installed && m.enabled && m.supported_tasks.some((task) => allowedTasks.includes(task)),
      );
      setModels(matching);
      if (matching.length > 0) {
        setSelectedModelId((prev) => {
          if (prev && matching.some((m) => m.id === prev)) return prev;
          const def = matching.find((m) => m.is_default) ?? matching[0];
          setThreshold(def.default_threshold);
          return def.id;
        });
      }
    } catch {
      // AI subsystem is optional; keep panel quiet if unavailable
    }
  }, [allowedTasks.join(',')]);

  const refreshSuggestions = useCallback(async () => {
    try {
      const list = await listSuggestions(projectId, { target_type: targetType, target_id: targetId, status: 'pending' });
      setSuggestions(list);
      onSuggestionsChange?.(list);
      setSelectedIds((prev) => {
        const valid = new Set(list.map((s) => s.id));
        return new Set([...prev].filter((id) => valid.has(id)));
      });
    } catch {
      // Ignore transient errors
    }
  }, [projectId, targetType, targetId, onSuggestionsChange]);

  useEffect(() => { void loadModels(); }, [loadModels]);
  useEffect(() => { void refreshSuggestions(); }, [refreshSuggestions]);

  const selectedModel = models.find((m) => m.id === selectedModelId) ?? null;
  const isSamModel = Boolean(selectedModel && selectedModel.prompt_modes.length > 0);

  const runPredict = useCallback(async (prompt?: { points?: number[][]; point_labels?: number[]; box?: number[] }) => {
    if (!selectedModel) return;
    setRunning(true);
    setError(null);
    try {
      const taskOverride = allowedTasks.includes(selectedModel.task_type)
        ? selectedModel.task_type
        : selectedModel.supported_tasks.find((task) => allowedTasks.includes(task));
      const res = await predictSingle(projectId, {
        target_type: targetType,
        target_id: targetId,
        model_id: selectedModel.id,
        task_override: taskOverride,
        threshold,
        prompt,
        replace_pending: !prompt,
      });
      setLastInfo(t.aiLatencyInfo(res.latency_ms, res.device));
      await refreshSuggestions();
    } catch (err) {
      showError(err);
    } finally {
      setRunning(false);
    }
  }, [selectedModel, allowedTasks, projectId, targetType, targetId, threshold, t, refreshSuggestions, showError]);

  useEffect(() => {
    if (!promptTrigger || promptTrigger.serial === 0 || !selectedModel) return;
    if (promptTrigger.point) {
      void runPredict({ points: [promptTrigger.point], point_labels: [1] });
    } else if (promptTrigger.box) {
      void runPredict({ box: promptTrigger.box });
    }
  }, [promptTrigger?.serial]);

  async function handleRemap(suggestionId: string, labelId: string) {
    setError(null);
    try {
      await updateSuggestion(projectId, suggestionId, { mapped_label_id: labelId });
      await refreshSuggestions();
    } catch (err) {
      showError(err);
    }
  }

  function startEditPayload(sug: AiSuggestion) {
    const p = sug.payload;
    if (typeof p.start === 'number' && typeof p.end === 'number') {
      setEditDraft({ start: p.start, end: p.end });
      setEditingId(sug.id);
    } else if (typeof p.x === 'number' && typeof p.y === 'number' && typeof p.width === 'number' && typeof p.height === 'number') {
      setEditDraft({ x: p.x, y: p.y, width: p.width, height: p.height });
      setEditingId(sug.id);
    }
  }

  async function saveEditPayload(sug: AiSuggestion) {
    setError(null);
    try {
      await updateSuggestion(projectId, sug.id, { payload: { ...sug.payload, ...editDraft } });
      setEditingId(null);
      await refreshSuggestions();
    } catch (err) {
      showError(err);
    }
  }

  async function handleApprove(ids: string[]) {
    if (ids.length === 0) return;
    setBusyAction(true);
    setError(null);
    try {
      const res = await approveSuggestions(projectId, ids);
      onApproved(res.saved, res.revision);
      await refreshSuggestions();
    } catch (err) {
      showError(err);
    } finally {
      setBusyAction(false);
    }
  }

  async function handleReject(ids: string[]) {
    if (ids.length === 0) return;
    setBusyAction(true);
    setError(null);
    try {
      await rejectSuggestions(projectId, ids);
      await refreshSuggestions();
    } catch (err) {
      showError(err);
    } finally {
      setBusyAction(false);
    }
  }

  const filtered = filterSuggestionsByConfidence(suggestions, minFilter);
  const hasStale = filtered.some((s) => isSuggestionStale(s, currentRevision));

  return (
    <section className="ai-panel" aria-label={t.aiAssist}>
      <div className="ai-inline-row" style={{ justifyContent: 'space-between' }}>
        <h3>{t.aiAssist}</h3>
        <a href="#/models" style={{ fontSize: '0.78rem' }}>{t.navModels} →</a>
      </div>

      {models.length === 0 ? (
        <p className="ai-notice">{t.aiNoModels}</p>
      ) : (
        <>
          <label className="ai-form-field">
            <span>{t.aiModelSelect}</span>
            <select
              value={selectedModelId}
              onChange={(e) => {
                const nextId = e.target.value;
                setSelectedModelId(nextId);
                const found = models.find((m) => m.id === nextId);
                if (found) setThreshold(found.default_threshold);
                if (onToggleAiPrompt) onToggleAiPrompt(false);
              }}
            >
              {models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name} ({m.fixed_classes ? t.fixedClassesBadge : t.zeroShotBadge})
                </option>
              ))}
            </select>
          </label>

          {selectedModel && (
            <p className="ai-notice">
              {selectedModel.fixed_classes ? t.aiFixedClassNotice : t.aiZeroShotNotice}
              {selectedModel.languages.length > 0 ? ` (${selectedModel.languages.slice(0, 5).join(', ')})` : ''}
            </p>
          )}

          <label className="ai-form-field">
            <span>{t.aiThreshold}: {Math.round(threshold * 100)}%</span>
            <input
              type="range"
              min={0}
              max={0.95}
              step={0.05}
              value={threshold}
              onChange={(e) => setThreshold(Number(e.target.value))}
            />
          </label>

          <div className="ai-inline-row">
            <button
              type="button"
              className="primary"
              disabled={running || !selectedModel}
              onClick={() => void runPredict()}
            >
              {running ? text.loading : (suggestions.length > 0 ? t.aiRegenerate : t.aiRunSingle)}
            </button>
            {isSamModel && onToggleAiPrompt && (
              <button
                type="button"
                aria-pressed={aiPromptActive}
                onClick={() => onToggleAiPrompt(!aiPromptActive)}
              >
                {t.aiPromptMode}
              </button>
            )}
            {lastInfo && <span className="ai-badge muted">{lastInfo}</span>}
          </div>

          {isSamModel && aiPromptActive && (
            <p className="ai-notice">{t.aiSegmentPointHint}</p>
          )}
        </>
      )}

      {error && <div role="alert" className="ai-warn-banner">{error}</div>}
      {hasStale && <div className="ai-warn-banner">{t.aiStaleWarning}</div>}

      <div className="ai-inline-row" style={{ justifyContent: 'space-between', marginTop: '0.2rem' }}>
        <strong>{t.aiSuggestionsHeading} ({filtered.length})</strong>
        {suggestions.length > 0 && (
          <label style={{ fontSize: '0.78rem', display: 'inline-flex', alignItems: 'center', gap: '0.3rem' }}>
            {t.aiMinConfidence} {Math.round(minFilter * 100)}%
            <input
              type="range"
              min={0}
              max={0.95}
              step={0.05}
              value={minFilter}
              onChange={(e) => setMinFilter(Number(e.target.value))}
              style={{ width: '70px' }}
            />
          </label>
        )}
      </div>

      <p className="ai-notice">{t.aiSuggestionsNotice}</p>

      {filtered.length > 0 && (
        <div className="ai-inline-row">
          <label style={{ fontSize: '0.8rem', display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}>
            <input
              type="checkbox"
              checked={filtered.length > 0 && filtered.every((s) => selectedIds.has(s.id))}
              onChange={(e) => {
                if (e.target.checked) setSelectedIds(new Set(filtered.map((s) => s.id)));
                else setSelectedIds(new Set());
              }}
            />
            {t.aiSelectAll}
          </label>
          <button
            type="button"
            disabled={busyAction || selectedIds.size === 0 || hasStale}
            onClick={() => void handleApprove([...selectedIds])}
          >
            {t.aiApproveSelected} ({selectedIds.size})
          </button>
          <button
            type="button"
            className="ghost"
            disabled={busyAction || selectedIds.size === 0}
            onClick={() => void handleReject([...selectedIds])}
          >
            {t.aiRejectSelected}
          </button>
        </div>
      )}

      {filtered.length === 0 ? (
        <p className="ai-notice">{t.aiNoSuggestions}</p>
      ) : (
        <div className="ai-suggestion-list">
          {filtered.map((sug) => {
            const stale = isSuggestionStale(sug, currentRevision);
            const approvable = canApproveSuggestion(sug, currentRevision);
            const checked = selectedIds.has(sug.id);
            const spanPreview = typeof sug.payload.text === 'string' ? sug.payload.text : null;
            const isEditable = (typeof sug.payload.start === 'number' && typeof sug.payload.end === 'number')
              || (typeof sug.payload.x === 'number' && typeof sug.payload.width === 'number' && !Array.isArray(sug.payload.points));
            return (
              <div key={sug.id} className="ai-suggestion-item">
                <div className="ai-suggestion-top">
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: '0.35rem', fontWeight: 600 }}>
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={(e) => {
                        setSelectedIds((prev) => {
                          const next = new Set(prev);
                          if (e.target.checked) next.add(sug.id);
                          else next.delete(sug.id);
                          return next;
                        });
                      }}
                    />
                    <span>{sug.suggested_label}</span>
                  </label>
                  <span className="ai-score-pill">{Math.round(sug.confidence * 100)}%</span>
                </div>

                {spanPreview && (
                  <span className="muted" style={{ fontSize: '0.78rem' }}>“{spanPreview}”</span>
                )}

                {editingId === sug.id && (
                  <div className="ai-inline-row" style={{ gap: '0.3rem' }}>
                    {Object.entries(editDraft).map(([k, val]) => (
                      <label key={k} style={{ fontSize: '0.72rem', display: 'inline-flex', alignItems: 'center', gap: '0.2rem' }}>
                        {k}
                        <input
                          type="number"
                          value={val}
                          onChange={(e) => setEditDraft((prev) => ({ ...prev, [k]: Number(e.target.value) }))}
                          style={{ width: '54px', padding: '0.15rem 0.25rem', fontSize: '0.75rem' }}
                        />
                      </label>
                    ))}
                    <button type="button" className="primary" style={{ padding: '0.2rem 0.45rem', fontSize: '0.75rem' }}
                      onClick={() => void saveEditPayload(sug)}>{text.save}</button>
                    <button type="button" className="ghost" style={{ padding: '0.2rem 0.4rem', fontSize: '0.75rem' }}
                      onClick={() => setEditingId(null)}>{text.cancel}</button>
                  </div>
                )}

                <div className="ai-inline-row" style={{ justifyContent: 'space-between' }}>
                  <select
                    aria-label={t.aiEditClass}
                    value={sug.mapped_label_id ?? ''}
                    onChange={(e) => void handleRemap(sug.id, e.target.value)}
                    style={{ flex: 1, minWidth: '100px', fontSize: '0.8rem', padding: '0.25rem' }}
                  >
                    <option value="">{t.aiUnmapped}</option>
                    {classes.map((lbl) => (
                      <option key={lbl.id} value={lbl.id}>{lbl.name}</option>
                    ))}
                  </select>
                  {isEditable && editingId !== sug.id && (
                    <button
                      type="button"
                      className="ghost"
                      style={{ padding: '0.25rem 0.45rem', fontSize: '0.78rem' }}
                      disabled={busyAction || stale}
                      onClick={() => startEditPayload(sug)}
                    >
                      ✎
                    </button>
                  )}
                  <button
                    type="button"
                    className="primary"
                    style={{ padding: '0.25rem 0.55rem', fontSize: '0.8rem' }}
                    disabled={busyAction || !approvable}
                    onClick={() => void handleApprove([sug.id])}
                  >
                    {t.aiApprove}
                  </button>
                  <button
                    type="button"
                    className="ghost"
                    style={{ padding: '0.25rem 0.5rem', fontSize: '0.8rem' }}
                    disabled={busyAction}
                    onClick={() => void handleReject([sug.id])}
                  >
                    {t.aiReject}
                  </button>
                </div>

                <span className="muted" style={{ fontSize: '0.72rem' }}>
                  {t.aiSourceTag(sug.model_id, sug.model_version)}
                </span>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
