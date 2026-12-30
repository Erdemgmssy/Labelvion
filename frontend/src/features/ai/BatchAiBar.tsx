import { useEffect, useState } from 'react';
import { cancelAiJob, getAiJob, listAiModels, startBatchPredict } from '../../api/ai';
import type { AiJob, AiModelEntry, AiTaskType } from '../../api/ai';
import { ApiError } from '../../api/workspace';
import { aiErrorText, aiMessages } from '../../locales/ai';
import type { Locale, Messages } from '../../locales/messages';
import './ai.css';

export function BatchAiBar({
  projectId,
  allowedTasks,
  locale,
  text,
}: {
  projectId: string;
  allowedTasks: AiTaskType[];
  locale: Locale;
  text: Messages;
}) {
  const t = aiMessages[locale];
  const [models, setModels] = useState<AiModelEntry[]>([]);
  const [modelId, setModelId] = useState('');
  const [onlyPending, setOnlyPending] = useState(true);
  const [threshold, setThreshold] = useState(0.35);
  const [job, setJob] = useState<AiJob | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    listAiModels().then((all) => {
      const matching = all.filter(
        (m) => m.installed && m.enabled && m.supported_tasks.some((task) => allowedTasks.includes(task)),
      );
      setModels(matching);
      if (matching.length > 0) {
        const def = matching.find((m) => m.is_default) ?? matching[0];
        setModelId(def.id);
        setThreshold(def.default_threshold);
      }
    }).catch(() => {});
  }, [allowedTasks.join(',')]);

  useEffect(() => {
    if (!job || (job.status !== 'queued' && job.status !== 'running')) return;
    const timer = window.setInterval(async () => {
      try {
        const latest = await getAiJob(job.id);
        setJob(latest);
        if (latest.status === 'failed' && latest.error_code) {
          setError(aiErrorText(locale, latest.error_code) ?? latest.error_code);
        }
      } catch {
        // Ignore transient poll errors
      }
    }, 500);
    return () => window.clearInterval(timer);
  }, [job, locale]);

  if (models.length === 0) return null;

  const running = job?.status === 'queued' || job?.status === 'running';
  const pct = job && job.total > 0 ? Math.min(100, Math.round((job.done / job.total) * 100)) : 0;

  async function handleStart() {
    setError(null);
    try {
      const chosen = models.find((m) => m.id === modelId);
      const taskOverride = chosen && allowedTasks.includes(chosen.task_type)
        ? chosen.task_type
        : chosen?.supported_tasks.find((task) => allowedTasks.includes(task));
      const started = await startBatchPredict(projectId, {
        model_id: modelId || undefined,
        task_override: taskOverride,
        only_pending: onlyPending,
        threshold,
      });
      setJob(started);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(aiErrorText(locale, err.code) ?? text.errors[err.code as keyof Messages['errors']] ?? err.code);
      } else {
        setError(text.errors.request_failed);
      }
    }
  }

  async function handleCancel() {
    if (!job) return;
    try {
      setJob(await cancelAiJob(job.id));
    } catch {
      // Ignore
    }
  }

  return (
    <div className="ai-panel" style={{ marginBottom: '0.85rem' }}>
      <div className="ai-inline-row" style={{ justifyContent: 'space-between' }}>
        <div className="ai-inline-row">
          <strong>{t.aiRunBatch}</strong>
          <select value={modelId} onChange={(e) => setModelId(e.target.value)} disabled={running}>
            {models.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select>
          <label style={{ fontSize: '0.82rem', display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}>
            <input type="checkbox" checked={onlyPending} onChange={(e) => setOnlyPending(e.target.checked)} disabled={running} />
            {t.aiBatchPendingOnly}
          </label>
          <label style={{ fontSize: '0.82rem', display: 'inline-flex', alignItems: 'center', gap: '0.25rem' }}>
            {t.aiThreshold} {Math.round(threshold * 100)}%
            <input type="range" min={0} max={0.95} step={0.05} value={threshold}
              onChange={(e) => setThreshold(Number(e.target.value))} disabled={running} style={{ width: '75px' }} />
          </label>
        </div>
        {running ? (
          <button type="button" className="danger" onClick={() => void handleCancel()}>{t.aiBatchCancel}</button>
        ) : (
          <button type="button" className="primary" onClick={() => void handleStart()}>{t.aiRunBatch}</button>
        )}
      </div>

      {running && job && (
        <div className="ai-progress-box">
          <span>{t.aiBatchProgress(job.done, job.total)}</span>
          <div className="ai-progress-track"><div className="ai-progress-fill" style={{ width: `${pct}%` }} /></div>
        </div>
      )}

      {job?.status === 'completed' && job.result && (
        <p className="ai-notice" role="status">
          {t.aiBatchDone(Number(job.result.processed ?? 0), Number(job.result.suggestions_created ?? 0))}
        </p>
      )}

      {error && <div role="alert" className="ai-warn-banner">{error}</div>}
    </div>
  );
}
