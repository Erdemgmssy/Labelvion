import { useCallback, useEffect, useState } from 'react';
import {
  cancelAiJob,
  deleteAiModel,
  disableAiModel,
  downloadAiModel,
  enableAiModel,
  getAiHardware,
  getAiJob,
  getAiModelManifest,
  listAiModels,
  setDefaultAiModel,
  unloadAiModels,
  updateAiSettings,
} from '../../api/ai';
import type { AiJob, AiModelEntry, AiTaskType, DevicePreference, HardwareStatus } from '../../api/ai';
import { ApiError } from '../../api/workspace';
import { Dialog } from '../../app/Dialog';
import { aiErrorText, aiMessages, formatBytesMb } from '../../locales/ai';
import type { Locale, Messages } from '../../locales/messages';
import './ai.css';

const TASK_FILTERS: (AiTaskType | 'all')[] = [
  'all',
  'object_detection',
  'polygon_segmentation',
  'image_classification',
  'text_classification',
  'span_annotation',
  'sentiment_analysis',
];

function taskLabel(locale: Locale, task: AiTaskType | 'all'): string {
  const m = aiMessages[locale];
  switch (task) {
    case 'all': return m.allTasks;
    case 'object_detection': return m.taskObjectDetection;
    case 'polygon_segmentation': return m.taskPolygonSegmentation;
    case 'image_classification': return m.taskImageClassification;
    case 'text_classification': return m.taskTextClassification;
    case 'span_annotation': return m.taskSpanAnnotation;
    case 'sentiment_analysis': return m.taskSentimentAnalysis;
  }
}

export function ModelManager({ locale, text, customDialog }: {
  locale: Locale;
  text: Messages;
  customDialog?: (props: { onClose: () => void; onImported: () => void }) => React.ReactNode;
}) {
  const t = aiMessages[locale];
  const [models, setModels] = useState<AiModelEntry[]>([]);
  const [hardware, setHardware] = useState<HardwareStatus | null>(null);
  const [filter, setFilter] = useState<AiTaskType | 'all'>('all');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [activeJobs, setActiveJobs] = useState<Record<string, AiJob>>({});
  const [confirmDownload, setConfirmDownload] = useState<AiModelEntry | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<AiModelEntry | null>(null);
  const [inspectModel, setInspectModel] = useState<AiModelEntry | null>(null);
  const [showCustom, setShowCustom] = useState(false);

  const showError = useCallback((err: unknown) => {
    if (err instanceof ApiError) {
      setError(aiErrorText(locale, err.code) ?? text.errors[err.code as keyof Messages['errors']] ?? err.code);
    } else if (err instanceof Error) {
      setError(err.message);
    } else {
      setError(text.errors.request_failed);
    }
  }, [locale, text.errors]);

  const refresh = useCallback(async () => {
    try {
      const [mList, hw] = await Promise.all([listAiModels(), getAiHardware()]);
      setModels(mList);
      setHardware(hw);
      setError(null);
    } catch (err) {
      showError(err);
    } finally {
      setLoading(false);
    }
  }, [showError]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    const pendingIds = Object.values(activeJobs)
      .filter((job) => job.status === 'queued' || job.status === 'running')
      .map((job) => job.id);
    if (pendingIds.length === 0) return;

    const timer = window.setInterval(async () => {
      let finishedAny = false;
      const updates: Record<string, AiJob> = {};
      for (const jobId of pendingIds) {
        try {
          const latest = await getAiJob(jobId);
          updates[jobId] = latest;
          if (latest.status === 'completed' || latest.status === 'failed' || latest.status === 'cancelled') {
            finishedAny = true;
            if (latest.status === 'failed' && latest.error_code) {
              setError(aiErrorText(locale, latest.error_code) ?? latest.error_code);
            }
          }
        } catch {
          // Ignore transient poll errors
        }
      }
      setActiveJobs((prev) => ({ ...prev, ...updates }));
      if (finishedAny) void refresh();
    }, 500);
    return () => window.clearInterval(timer);
  }, [activeJobs, locale, refresh]);

  async function startDownload(model: AiModelEntry) {
    setConfirmDownload(null);
    setError(null);
    try {
      const job = await downloadAiModel(model.id);
      setActiveJobs((prev) => ({ ...prev, [job.id]: job }));
    } catch (err) {
      showError(err);
    }
  }

  async function handleCancelDownload(jobId: string) {
    try {
      const updated = await cancelAiJob(jobId);
      setActiveJobs((prev) => ({ ...prev, [jobId]: updated }));
    } catch (err) {
      showError(err);
    }
  }

  async function handleToggle(model: AiModelEntry) {
    setBusyId(model.id);
    setError(null);
    try {
      if (model.enabled) await disableAiModel(model.id);
      else await enableAiModel(model.id);
      await refresh();
    } catch (err) {
      showError(err);
    } finally {
      setBusyId(null);
    }
  }

  async function handleSetDefault(model: AiModelEntry) {
    setBusyId(model.id);
    setError(null);
    try {
      await setDefaultAiModel(model.id);
      await refresh();
    } catch (err) {
      showError(err);
    } finally {
      setBusyId(null);
    }
  }

  async function handleDelete(model: AiModelEntry) {
    setConfirmDelete(null);
    setBusyId(model.id);
    setError(null);
    try {
      await deleteAiModel(model.id);
      await refresh();
    } catch (err) {
      showError(err);
    } finally {
      setBusyId(null);
    }
  }

  async function handleExportManifest(model: AiModelEntry) {
    try {
      const manifest = await getAiModelManifest(model.id);
      const blob = new Blob([JSON.stringify(manifest, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${model.id}-manifest.json`;
      document.body.append(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
    } catch (err) {
      showError(err);
    }
  }

  async function handleDeviceChange(device: DevicePreference) {
    setError(null);
    try {
      const res = await updateAiSettings({ preferred_device: device });
      setHardware(res.hardware);
      await refresh();
    } catch (err) {
      showError(err);
    }
  }

  async function handleMaxLoadedChange(limit: number) {
    setError(null);
    try {
      const res = await updateAiSettings({ max_loaded_models: limit });
      setHardware(res.hardware);
    } catch (err) {
      showError(err);
    }
  }

  async function handleUnloadAll() {
    setError(null);
    try {
      await unloadAiModels();
      await refresh();
    } catch (err) {
      showError(err);
    }
  }

  const visible = filter === 'all'
    ? models
    : models.filter((m) => m.supported_tasks.includes(filter));

  const jobByModel = new Map<string, AiJob>();
  for (const job of Object.values(activeJobs)) {
    if (job.model_id && (job.status === 'queued' || job.status === 'running')) {
      jobByModel.set(job.model_id, job);
    }
  }

  return (
    <section className="ai-page">
      <div className="ai-header">
        <div>
          <a href="#/projects" className="back-link">← {text.backToProjects}</a>
          <h1>{t.title}</h1>
          <p className="muted">{t.subtitle}</p>
        </div>
        {customDialog && (
          <button type="button" className="primary" onClick={() => setShowCustom(true)}>
            + {t.addCustomModel}
          </button>
        )}
      </div>

      {error && (
        <div role="alert" className="error-banner">
          <span>{error}</span>
          <button type="button" className="ghost" onClick={() => setError(null)}>{text.close}</button>
        </div>
      )}

      {hardware && (
        <div className="ai-hardware-card">
          <div className="ai-inline-row" style={{ justifyContent: 'space-between' }}>
            <strong>{t.hardwareHeading}</strong>
            <span className={`ai-badge ${hardware.ort_available ? 'installed' : 'warn'}`}>
              {hardware.ort_available
                ? `${t.runtimeReady} (${hardware.ort_version ?? ''})`
                : t.runtimeMissing}
            </span>
          </div>
          <div className="ai-hardware-grid">
            <div>
              <span className="ai-stat-label">{t.activeDevice}</span>
              <span className="ai-stat-value">{hardware.active_device.toUpperCase()}</span>
            </div>
            <label className="ai-form-field">
              <span className="ai-stat-label">{t.preferredDevice}</span>
              <select
                value={hardware.preferred_device}
                onChange={(e) => handleDeviceChange(e.target.value as DevicePreference)}
              >
                <option value="auto">{t.deviceAuto}</option>
                <option value="cpu">{t.deviceCpu}</option>
                <option value="directml">{t.deviceDirectml}</option>
                <option value="cuda">{t.deviceCuda}</option>
              </select>
            </label>
            <label className="ai-form-field">
              <span className="ai-stat-label">{t.maxLoaded}</span>
              <select
                value={hardware.max_loaded_models}
                onChange={(e) => handleMaxLoadedChange(Number(e.target.value))}
              >
                {[1, 2, 3, 4].map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
            </label>
            <div>
              <span className="ai-stat-label">{t.loadedModels} / {t.memoryUsage}</span>
              <span className="ai-stat-value">
                {hardware.loaded_models.length}
                {hardware.memory_rss_mb !== null ? ` · ${hardware.memory_rss_mb} MB` : ''}
              </span>
            </div>
            <div>
              <button
                type="button"
                disabled={hardware.loaded_models.length === 0}
                onClick={handleUnloadAll}
              >
                {t.unloadAll}
              </button>
            </div>
          </div>
          {hardware.fallback_to_cpu && (
            <div className="ai-warn-banner">{t.cpuFallbackNotice}</div>
          )}
        </div>
      )}

      <div className="ai-filter-row" role="tablist" aria-label={t.allTasks}>
        {TASK_FILTERS.map((task) => (
          <button
            key={task}
            type="button"
            role="tab"
            aria-selected={filter === task}
            className={`ai-filter-pill ${filter === task ? 'active' : ''}`}
            onClick={() => setFilter(task)}
          >
            {taskLabel(locale, task)}
          </button>
        ))}
      </div>

      {loading ? (
        <p className="muted">{text.loading}</p>
      ) : visible.length === 0 ? (
        <p className="muted">{t.noModelsMatch}</p>
      ) : (
        <div className="ai-model-grid">
          {visible.map((model) => {
            const dlJob = jobByModel.get(model.id);
            const pct = dlJob && dlJob.total > 0 ? Math.min(100, Math.round((dlJob.done / dlJob.total) * 100)) : 0;
            return (
              <article key={model.id} className="ai-model-card">
                <div className="ai-model-head">
                  <div>
                    <h3>{model.name}</h3>
                    <span className="ai-model-version">v{model.version} · {model.adapter}</span>
                  </div>
                  <span className={`ai-badge ${model.installed ? 'installed' : 'muted'}`}>
                    {model.installed ? t.installed : t.notInstalled}
                  </span>
                </div>

                <div className="ai-badges">
                  <span className="ai-badge info">
                    {model.source === 'catalog' ? t.sourceCatalog : t.sourceCustom}
                  </span>
                  {model.supported_tasks.map((task) => (
                    <span key={task} className="ai-badge">{taskLabel(locale, task)}</span>
                  ))}
                  {model.installed && (
                    <span className={`ai-badge ${model.enabled ? 'installed' : 'muted'}`}>
                      {model.enabled ? t.enabled : t.disabled}
                    </span>
                  )}
                  {model.is_default && <span className="ai-badge warn">{t.defaultBadge}</span>}
                  {model.loaded && <span className="ai-badge info">{t.loadedBadge}</span>}
                  <span className="ai-badge muted">
                    {model.fixed_classes ? t.fixedClassesBadge : t.zeroShotBadge}
                  </span>
                </div>

                <p className="ai-model-desc">
                  {locale === 'tr' ? (model.description_tr || model.description_en) : (model.description_en || model.description_tr)}
                </p>

                <dl className="ai-meta-list">
                  <div>
                    <dt>{t.sizeLabel}</dt>
                    <dd>{formatBytesMb(model.size_bytes)} MB</dd>
                  </div>
                  <div>
                    <dt>{t.licenseLabel}</dt>
                    <dd>{model.license}</dd>
                  </div>
                  <div>
                    <dt>{t.cpuGpuLabel}</dt>
                    <dd>
                      {model.hardware.supports_cpu ? 'CPU' : ''}
                      {model.hardware.supports_cpu && model.hardware.supports_gpu ? ' / ' : ''}
                      {model.hardware.supports_gpu ? 'GPU' : ''}
                      {' · '}{model.hardware.min_ram_gb} GB RAM
                    </dd>
                  </div>
                  <div>
                    <dt>{t.languagesLabel}</dt>
                    <dd>{model.languages.length > 0 ? model.languages.slice(0, 4).join(', ') : '—'}</dd>
                  </div>
                </dl>

                {dlJob && (
                  <div className="ai-progress-box">
                    <div className="ai-inline-row" style={{ justifyContent: 'space-between' }}>
                      <span>{t.downloading}</span>
                      <strong>{pct}%</strong>
                    </div>
                    <div className="ai-progress-track">
                      <div className="ai-progress-fill" style={{ width: `${pct}%` }} />
                    </div>
                    <button type="button" className="ghost" onClick={() => handleCancelDownload(dlJob.id)}>
                      {t.cancelDownload}
                    </button>
                  </div>
                )}

                <div className="ai-actions">
                  {!model.installed && model.source === 'catalog' && !dlJob && (
                    <button type="button" className="primary" onClick={() => setConfirmDownload(model)}>
                      {t.download} ({formatBytesMb(model.size_bytes)} MB)
                    </button>
                  )}
                  {model.installed && model.update_available && !dlJob && (
                    <button type="button" className="primary" onClick={() => setConfirmDownload(model)}>
                      {t.update}
                    </button>
                  )}
                  {model.installed && (
                    <>
                      <button type="button" disabled={busyId === model.id} onClick={() => handleToggle(model)}>
                        {model.enabled ? t.disable : t.enable}
                      </button>
                      {!model.is_default && (
                        <button type="button" disabled={busyId === model.id} onClick={() => handleSetDefault(model)}>
                          {t.setDefault}
                        </button>
                      )}
                      <button type="button" className="danger" disabled={busyId === model.id} onClick={() => setConfirmDelete(model)}>
                        {t.deleteModel}
                      </button>
                    </>
                  )}
                  <button type="button" className="ghost" onClick={() => setInspectModel(model)}>
                    {t.inspect}
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      )}

      {confirmDownload && (
        <Dialog title={t.downloadConfirmTitle} close={() => setConfirmDownload(null)} closeText={text.close}>
          <p>{t.downloadConfirmBody(confirmDownload.name, formatBytesMb(confirmDownload.size_bytes), confirmDownload.license)}</p>
          <p className="muted" style={{ fontSize: '0.82rem', wordBreak: 'break-all' }}>
            {t.sourceLabel}: {confirmDownload.model_source}
          </p>
          <div className="dialog-actions">
            <button type="button" onClick={() => setConfirmDownload(null)}>{text.cancel}</button>
            <button type="button" className="primary" onClick={() => startDownload(confirmDownload)}>
              {t.confirmDownloadButton}
            </button>
          </div>
        </Dialog>
      )}

      {confirmDelete && (
        <Dialog title={t.deleteConfirmTitle} close={() => setConfirmDelete(null)} closeText={text.close}>
          <p>{t.deleteConfirmBody(confirmDelete.name)}</p>
          <div className="dialog-actions">
            <button type="button" onClick={() => setConfirmDelete(null)}>{text.cancel}</button>
            <button type="button" className="danger" onClick={() => handleDelete(confirmDelete)}>
              {t.deleteModel}
            </button>
          </div>
        </Dialog>
      )}

      {inspectModel && (
        <Dialog title={`${t.detailsTitle}: ${inspectModel.name}`} close={() => setInspectModel(null)} closeText={text.close} wide>
          <dl className="ai-meta-list" style={{ marginBottom: '0.75rem' }}>
            <div><dt>ID</dt><dd>{inspectModel.id}</dd></div>
            <div><dt>{t.licenseLabel}</dt><dd>{inspectModel.license} (weights: {inspectModel.weight_license})</dd></div>
            <div><dt>{t.sourceLabel}</dt><dd>{inspectModel.model_source}</dd></div>
            <div><dt>Upstream</dt><dd>{inspectModel.upstream_repo ?? '—'}</dd></div>
            <div><dt>{t.classesLabel}</dt><dd>{inspectModel.classes.slice(0, 12).join(', ')}{inspectModel.classes.length > 12 ? ` (+${inspectModel.classes.length - 12})` : ''}</dd></div>
            <div><dt>{t.hardwareLabel}</dt><dd>RAM ≥ {inspectModel.hardware.min_ram_gb} GB · Disk {inspectModel.hardware.disk_mb} MB</dd></div>
          </dl>
          <pre className="ai-pre-json">{JSON.stringify(inspectModel.manifest, null, 2)}</pre>
          <div className="dialog-actions">
            <button type="button" onClick={() => handleExportManifest(inspectModel)}>{t.exportManifest}</button>
            <button type="button" className="primary" onClick={() => setInspectModel(null)}>{text.close}</button>
          </div>
        </Dialog>
      )}

      {showCustom && customDialog && customDialog({
        onClose: () => setShowCustom(false),
        onImported: () => {
          setShowCustom(false);
          void refresh();
        },
      })}
    </section>
  );
}
