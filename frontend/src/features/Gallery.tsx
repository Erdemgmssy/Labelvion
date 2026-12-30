import { useEffect, useRef, useState } from 'react';
import type { AiTaskType } from '../api/ai';
import { assetMedia, assetQuery, errorCode, projectPath, uploadAssets } from '../api/workspace';
import type { Asset, AssetPage, Label, TaskType, UploadResult } from '../api/workspace';
import { Dialog } from '../app/Dialog';
import { RequestError } from '../app/RequestError';
import { useQuery } from '../app/useQuery';
import { BatchAiBar } from './ai/BatchAiBar';
import { errorMessage } from '../locales/messages';
import type { Locale, Messages } from '../locales/messages';
import type { EditorMessages } from '../locales/editor';
import { galleryRoute } from './editor/navigation';
import type { GalleryContext } from './editor/navigation';

const statuses = ['pending', 'labeled', 'negative'] as const;
const splits = ['unassigned', 'train', 'val', 'test'] as const;

function AssetImage(props: { src: string; name: string; unavailable: string; lazy?: boolean }) {
  return <ImageState key={props.src} {...props} />;
}

function ImageState({ src, name, unavailable, lazy }: { src: string; name: string; unavailable: string; lazy?: boolean }) {
  const [failed, setFailed] = useState(false);
  return failed ? <span className="missing-preview">{unavailable}</span>
    : <img src={src} alt={name} loading={lazy ? 'lazy' : 'eager'} onError={() => setFailed(true)} />;
}

export function Gallery({ projectId, taskType = 'object_detection', locale = 'en', text, editor, context, splitRevision }: {
  projectId: string; taskType?: TaskType; locale?: Locale; text: Messages; editor: EditorMessages; context: GalleryContext; splitRevision: number;
}) {
  const aiTasks: AiTaskType[] = taskType === 'image_classification' ? ['image_classification'] : ['object_detection'];
  const [page, setPage] = useState(context.page);
  const [status, setStatus] = useState(context.status);
  const [split, setSplit] = useState(context.split);
  const [label, setLabel] = useState(context.label ?? '');
  const [preview, setPreview] = useState<Asset>();
  const [results, setResults] = useState<UploadResult[]>([]);
  const [progress, setProgress] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);
  const [uploadError, setUploadError] = useState('');
  const input = useRef<HTMLInputElement>(null);
  const upload = useRef<AbortController | null>(null);
  const labels = useQuery<Label[]>(`${projectPath(projectId)}/labels`);
  const images = useQuery<AssetPage>(assetQuery(projectId, page, status, split, label));
  const pageCount = Math.max(1, Math.ceil((images.data?.total ?? 0) / (images.data?.page_size ?? 24)));

  useEffect(() => () => upload.current?.abort(), []);

  useEffect(() => { if (splitRevision) { images.refresh(); labels.refresh(); } }, [splitRevision]);

  useEffect(() => {
    if (images.data && page > pageCount) setPage(pageCount);
  }, [images.data, page, pageCount]);

  async function importFiles(files: File[]) {
    if (!files.length || upload.current) return;
    setUploadError('');
    setResults([]);
    if (files.length > 20) { setUploadError('too_many_files'); return; }
    if (files.reduce((size, file) => size + file.size, 0) >= 100 * 1024 * 1024) { setUploadError('body_limit'); return; }
    const request = new AbortController();
    upload.current = request;
    setProgress(0);
    try {
      setResults(await uploadAssets(projectId, files, setProgress, request.signal));
      setPage(1);
      images.refresh();
    } catch (failure) {
      if (!request.signal.aborted) setUploadError(errorCode(failure));
    } finally {
      upload.current = null;
      if (!request.signal.aborted) setProgress(null);
    }
  }

  return (
    <section className="gallery" aria-label={text.gallery}>
      <div className={`dropzone${dragging ? ' is-dragging' : ''}`}
        onDragOver={(event) => { event.preventDefault(); if (progress === null) setDragging(true); }}
        onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setDragging(false); }}
        onDrop={(event) => { event.preventDefault(); setDragging(false); void importFiles(Array.from(event.dataTransfer.files)); }}>
        <div className="upload-icon" aria-hidden="true">↑</div>
        <div className="drop-copy"><h2>{text.importImages}</h2><p>{text.dropImages}</p><small>{text.uploadRules}</small></div>
        <input ref={input} type="file" accept=".jpg,.jpeg,.png,image/jpeg,image/png" multiple hidden
          onChange={(event) => { const files = Array.from(event.target.files ?? []); event.target.value = ''; void importFiles(files); }} />
        <button className="primary" type="button" disabled={progress !== null} onClick={() => input.current?.click()}>{text.chooseFiles}</button>
      </div>
      {progress !== null && <div className="upload-progress"><span role="status">{progress === 100 ? text.preparingImages : text.uploadProgress(progress)}</span>
        <progress aria-label={text.importImages} max={100} value={progress} /></div>}
      {uploadError && <p className="error" role="alert">{errorMessage(text, uploadError)}</p>}
      {results.length > 0 && <section className="panel upload-results" aria-live="polite"><div className="upload-result-heading"><h2>{text.uploadResults}</h2>
        <button type="button" className="icon-button" aria-label={text.dismissResults} onClick={() => setResults([])}>×</button></div>
        <ul>{results.map((result, index) => <li key={`${index}-${result.name}`}><span>{result.name}</span>
          <span className={result.error ? 'error-text' : 'success-text'}>{result.error ? errorMessage(text, result.error) : text.uploaded}</span>
        </li>)}</ul>
      </section>}
      <BatchAiBar projectId={projectId} allowedTasks={aiTasks} locale={locale} text={text} />
      <div className="gallery-toolbar">
        <h2>{images.data ? text.totalImages(images.data.total) : text.gallery}</h2>
        <div className="filters">
          <label>{text.status}<select value={status} onChange={(event) => { setPage(1); setStatus(event.target.value); }}>
            <option value="">{text.allStatuses}</option>{statuses.map((item) => <option key={item} value={item}>{text[item]}</option>)}
          </select></label>
          <label>{text.split}<select value={split} onChange={(event) => { setPage(1); setSplit(event.target.value); }}>
            <option value="">{text.allSplits}</option>{splits.map((item) => <option key={item} value={item}>{text[item]}</option>)}
          </select></label>
          <label>{text.classFilter}<select value={label} onChange={(event) => { setPage(1); setLabel(event.target.value); }}>
            <option value="">{text.allClasses}</option>{labels.data?.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select></label>
        </div>
      </div>
      {images.loading && <p role="status">{text.loading}</p>}
      {images.error && <RequestError code={images.error} text={text} retry={images.refresh} />}
      {images.data?.items.length === 0 && <div className="empty"><h2>{text.noImages}</h2><p>{text.noImagesHint}</p></div>}
      <div className="asset-grid">
        {images.data?.items.map((asset) => <article key={asset.id} className="asset-card"><button type="button" className="asset-open" onClick={() => setPreview(asset)}>
          <span className="asset-thumb"><AssetImage src={assetMedia(projectId, asset.id, true)} name="" unavailable={text.previewMissing} lazy /></span>
          <span className="asset-info"><strong title={asset.original_name}>{asset.original_name}</strong>
            <span>{asset.width} × {asset.height} <span aria-hidden="true">·</span> <span className={`editor-badge badge-${asset.status}`}>{text[asset.status]}</span></span></span>
        </button><a className="asset-edit" href={galleryRoute(projectId, { status, split, label, page }, asset.id)}>{editor.edit} <span aria-hidden="true">→</span></a></article>)}
      </div>
      {images.data && pageCount > 1 && <div className="pagination">
        <button type="button" disabled={page <= 1} onClick={() => setPage(page - 1)}>{text.previous}</button>
        <span>{text.page(page, pageCount)}</span>
        <button type="button" disabled={page >= pageCount} onClick={() => setPage(page + 1)}>{text.next}</button>
      </div>}
      {preview && <Dialog title={preview.original_name} close={() => setPreview(undefined)} closeText={text.close} wide>
        <div className="large-preview"><AssetImage src={assetMedia(projectId, preview.id)} name={preview.original_name} unavailable={text.previewMissing} /></div>
        <p className="preview-details">{preview.width} × {preview.height} · {text[preview.status]} · {text[preview.split]}</p>
        <div className="actions editor-dialog-actions"><a className="editor-action-link" href={galleryRoute(projectId, { status, split, label, page }, preview.id)}>{editor.edit}</a></div>
      </Dialog>}
    </section>
  );
}
