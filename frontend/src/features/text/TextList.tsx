import { useEffect, useRef, useState } from 'react';
import type { AiTaskType } from '../../api/ai';
import { errorCode, importTextFiles, previewTextFiles, projectPath, textQuery } from '../../api/workspace';
import type { Label, Project, TextImportPreview, TextImportResult, TextItemPage, TxtMode } from '../../api/workspace';
import { RequestError } from '../../app/RequestError';
import { useQuery } from '../../app/useQuery';
import { BatchAiBar } from '../ai/BatchAiBar';
import { errorMessage } from '../../locales/messages';
import type { Locale, Messages } from '../../locales/messages';
import { displayLabelName, textMessages } from '../../locales/text';
import { textRoute } from '../editor/navigation';
import type { GalleryContext } from '../editor/navigation';
import './text.css';

const statuses = ['pending', 'labeled', 'negative'] as const;
const splits = ['unassigned', 'train', 'val', 'test'] as const;

export function TextList({ project, text, locale, context, splitRevision }: {
  project: Project; text: Messages; locale: Locale; context: GalleryContext; splitRevision: number;
}) {
  const t = textMessages[locale];
  const [page, setPage] = useState(context.page);
  const [status, setStatus] = useState(context.status);
  const [split, setSplit] = useState(context.split);
  const [label, setLabel] = useState(context.label ?? '');
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [txtMode, setTxtMode] = useState<TxtMode>('document');
  const [csvColumn, setCsvColumn] = useState('');
  const [preview, setPreview] = useState<TextImportPreview | null>(null);
  const [result, setResult] = useState<TextImportResult | null>(null);
  const [busy, setBusy] = useState<'preview' | 'import' | ''>('');
  const [dragging, setDragging] = useState(false);
  const [uploadError, setUploadError] = useState('');
  const input = useRef<HTMLInputElement>(null);
  const active = useRef<AbortController | null>(null);

  const labels = useQuery<Label[]>(`${projectPath(project.id)}/labels`);
  const items = useQuery<TextItemPage>(textQuery(project.id, page, status, split, label));
  const pageCount = Math.max(1, Math.ceil((items.data?.total ?? 0) / (items.data?.page_size ?? 24)));
  const labelMap = new Map((labels.data ?? []).map((item) => [item.id, item.name]));

  useEffect(() => () => active.current?.abort(), []);
  useEffect(() => {
    if (splitRevision) { items.refresh(); labels.refresh(); }
  }, [splitRevision]);
  useEffect(() => {
    if (items.data && page > pageCount) setPage(pageCount);
  }, [items.data, page, pageCount]);

  async function runPreview(files: File[], nextTxtMode: TxtMode, nextCsvCol: string) {
    if (!files.length) return;
    active.current?.abort();
    setUploadError('');
    setResult(null);
    if (files.length > 20) { setUploadError('too_many_files'); return; }
    if (files.reduce((sum, file) => sum + file.size, 0) > 50 * 1024 * 1024) { setUploadError('body_limit'); return; }
    const controller = new AbortController();
    active.current = controller;
    setBusy('preview');
    try {
      setPreview(await previewTextFiles(project.id, files, nextTxtMode, nextCsvCol, controller.signal));
    } catch (failure) {
      if (!controller.signal.aborted) { setPreview(null); setUploadError(errorCode(failure)); }
    } finally {
      if (!controller.signal.aborted) setBusy('');
    }
  }

  function pickFiles(files: File[]) {
    if (!files.length) return;
    setSelectedFiles(files);
    setCsvColumn('');
    void runPreview(files, txtMode, '');
  }

  async function confirmImport() {
    if (!selectedFiles.length || busy) return;
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    setBusy('import');
    setUploadError('');
    try {
      const outcome = await importTextFiles(project.id, selectedFiles, txtMode, csvColumn, controller.signal);
      if (!controller.signal.aborted) {
        setResult(outcome);
        setPreview(null);
        setSelectedFiles([]);
        setPage(1);
        items.refresh();
      }
    } catch (failure) {
      if (!controller.signal.aborted) setUploadError(errorCode(failure));
    } finally {
      if (!controller.signal.aborted) setBusy('');
    }
  }

  const detectedColumns = Array.from(new Set((preview?.files ?? []).flatMap((f) => f.columns)));
  const aiTasks: AiTaskType[] = project.task_type === 'span_annotation'
    ? ['span_annotation']
    : project.template === 'sentiment_analysis'
      ? ['sentiment_analysis', 'text_classification']
      : ['text_classification'];

  return (
    <section className="gallery" aria-label={text.texts}>
      {project.template === 'sentiment_analysis' && <p className="muted" style={{ marginBottom: '.85rem' }}>{t.sentimentHint}</p>}
      <div
        className={`dropzone${dragging ? ' is-dragging' : ''}`}
        onDragOver={(event) => { event.preventDefault(); if (!busy) setDragging(true); }}
        onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false); }}
        onDrop={(event) => { event.preventDefault(); setDragging(false); pickFiles(Array.from(event.dataTransfer.files)); }}
      >
        <div className="upload-icon" aria-hidden="true">↑</div>
        <div className="drop-copy"><h2>{t.importTexts}</h2><p>{t.dropTexts}</p><small>{t.uploadRules}</small></div>
        <input ref={input} type="file" accept=".txt,.csv,text/plain,text/csv" multiple hidden
          onChange={(event) => { const files = Array.from(event.target.files ?? []); event.target.value = ''; pickFiles(files); }} />
        <button className="primary" type="button" disabled={!!busy} onClick={() => input.current?.click()}>{text.chooseFiles}</button>
      </div>

      {selectedFiles.length > 0 && (
        <div className="text-import-options">
          <label>{t.txtMode}
            <select value={txtMode} disabled={!!busy} onChange={(event) => {
              const next = event.target.value as TxtMode;
              setTxtMode(next);
              void runPreview(selectedFiles, next, csvColumn);
            }}>
              <option value="document">{t.txtDocument}</option>
              <option value="lines">{t.txtLines}</option>
            </select>
          </label>
          {detectedColumns.length > 0 && (
            <label>{t.csvColumn}
              <select value={csvColumn} disabled={!!busy} onChange={(event) => {
                const next = event.target.value;
                setCsvColumn(next);
                void runPreview(selectedFiles, txtMode, next);
              }}>
                <option value="">{t.csvAuto}</option>
                {detectedColumns.map((col) => <option key={col} value={col}>{col}</option>)}
              </select>
            </label>
          )}
        </div>
      )}

      {busy && <p role="status" className="upload-progress">{busy === 'preview' ? t.previewing : t.importing}</p>}
      {uploadError && <p className="error" role="alert">{errorMessage(text, uploadError)}</p>}

      {preview && (
        <section className="panel text-preview-panel" aria-live="polite">
          <div className="text-preview-head">
            <div>
              <h2>{t.previewHeading}</h2>
              <p className="muted">{t.previewSummary(preview.total_valid, preview.total_duplicates, preview.total_empty)}</p>
            </div>
            <div className="actions">
              <button type="button" disabled={!!busy} onClick={() => { setSelectedFiles([]); setPreview(null); setUploadError(''); }}>{t.clearSelection}</button>
              <button className="primary" type="button" disabled={!!busy || preview.total_valid === 0} onClick={() => void confirmImport()}>{t.importConfirm}</button>
            </div>
          </div>
          <ul className="upload-results" style={{ margin: 0, padding: 0, border: 0 }}>
            {preview.files.map((item, idx) => (
              <li key={`${idx}-${item.name}`}>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <strong>{item.name}</strong>
                  {item.selected_column && <span className="muted"> · {item.selected_column}</span>}
                  {item.samples.length > 0 && (
                    <ul className="text-preview-samples">
                      {item.samples.map((sample, sIdx) => <li key={sIdx}>{sample}</li>)}
                    </ul>
                  )}
                </div>
                <span className={item.error ? 'error-text' : 'success-text'}>
                  {item.error ? errorMessage(text, item.error) : t.previewFileSummary(item.valid, item.duplicates, item.skipped_empty)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      {result && (
        <section className="panel upload-results" aria-live="polite">
          <div className="upload-result-heading">
            <h2>{text.uploadResults} — {t.importComplete(result.total_imported, result.total_duplicates)}</h2>
            <button type="button" className="icon-button" aria-label={text.dismissResults} onClick={() => setResult(null)}>×</button>
          </div>
          <ul>
            {result.files.map((item, idx) => (
              <li key={`${idx}-${item.name}`}>
                <span>{item.name}</span>
                <span className={item.error ? 'error-text' : 'success-text'}>
                  {item.error ? errorMessage(text, item.error) : t.fileSummary(item.imported, item.duplicates, item.skipped_empty)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <BatchAiBar projectId={project.id} allowedTasks={aiTasks} locale={locale} text={text} />
      <div className="gallery-toolbar">
        <h2>{items.data ? text.totalTexts(items.data.total) : text.texts}</h2>
        <div className="filters">
          <label>{text.status}<select value={status} onChange={(event) => { setPage(1); setStatus(event.target.value); }}>
            <option value="">{text.allStatuses}</option>{statuses.map((item) => <option key={item} value={item}>{text[item]}</option>)}
          </select></label>
          <label>{text.split}<select value={split} onChange={(event) => { setPage(1); setSplit(event.target.value); }}>
            <option value="">{text.allSplits}</option>{splits.map((item) => <option key={item} value={item}>{text[item]}</option>)}
          </select></label>
          <label>{text.classFilter}<select value={label} onChange={(event) => { setPage(1); setLabel(event.target.value); }}>
            <option value="">{text.allClasses}</option>{labels.data?.map((item) => (
              <option key={item.id} value={item.id}>{displayLabelName(item.name, locale, project.template)}</option>
            ))}
          </select></label>
        </div>
      </div>

      {items.loading && <p role="status">{text.loading}</p>}
      {items.error && <RequestError code={items.error} text={text} retry={items.refresh} />}
      {items.data?.items.length === 0 && <div className="empty"><h2>{text.noTexts}</h2><p>{text.noTextsHint}</p></div>}

      <div className="text-list">
        {items.data?.items.map((item) => (
          <a key={item.id} className="panel text-card" href={textRoute(project.id, { status, split, label, page }, item.id)}>
            <div className="text-card-head">
              <strong>{item.original_name}{item.source_row ? ` #${item.source_row}` : ''}</strong>
              <span className={`editor-badge badge-${item.status}`}>{text[item.status]}</span>
            </div>
            <p className="text-card-preview">{item.preview}</p>
            <div className="text-card-meta">
              <span>{t.characters(item.char_count)}</span>
              <span>{text[item.split]}</span>
              {item.classification_label_id && labelMap.has(item.classification_label_id) && (
                <span className="editor-badge badge-labeled">
                  {displayLabelName(labelMap.get(item.classification_label_id)!, locale, project.template)}
                </span>
              )}
              {project.task_type === 'span_annotation' && <span>{t.spansCount(item.span_count)}</span>}
              <span style={{ marginLeft: 'auto', color: 'var(--accent)', fontWeight: 600 }}>{t.editText} →</span>
            </div>
          </a>
        ))}
      </div>

      {items.data && pageCount > 1 && <div className="pagination">
        <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)}>{text.previous}</button>
        <span>{text.page(page, pageCount)}</span>
        <button type="button" disabled={page >= pageCount} onClick={() => setPage(page + 1)}>{text.next}</button>
      </div>}
    </section>
  );
}
