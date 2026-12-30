import { useEffect, useRef, useState } from 'react';
import type { ExportPreview } from '../../api/dataset';
import { downloadExport, errorCode, isTextTask, projectPath } from '../../api/workspace';
import type { ExportFormat } from '../../api/workspace';
import { RequestError } from '../../app/RequestError';
import { useQuery } from '../../app/useQuery';
import { errorMessage } from '../../locales/messages';
import { Findings, ImageLink, Metrics, PagedRows, SplitDistribution, issueText } from './Report';
import type { DatasetProps } from './Report';

export function Export({ projectId, text, data, locale = 'tr', isText, template }: DatasetProps) {
  const query = useQuery<ExportPreview>(`${projectPath(projectId)}/exports/preview`);
  const [format, setFormat] = useState<ExportFormat>('yolo');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [downloaded, setDownloaded] = useState(false);
  const active = useRef<AbortController | null>(null);

  useEffect(() => () => active.current?.abort(), []);

  const availableFormats: ExportFormat[] = query.data?.formats?.length
    ? query.data.formats
    : ['yolo', 'coco', 'yolo_seg', 'coco_seg'];
  const selectedFormat: ExportFormat = availableFormats.includes(format) ? format : availableFormats[0];

  async function download() {
    if (!query.data?.ready || busy) return;
    const request = new AbortController();
    active.current = request;
    setBusy(true);
    setDownloaded(false);
    setError('');
    try {
      await downloadExport(projectId, selectedFormat, query.data.token, request.signal);
      if (!request.signal.aborted) setDownloaded(true);
    } catch (failure) {
      if (!request.signal.aborted) {
        const code = errorCode(failure);
        setError(code);
        if (code === 'export_preview_changed' || code === 'export_blocked') query.refresh();
      }
    } finally {
      if (!request.signal.aborted) setBusy(false);
    }
  }

  if (query.error) return <RequestError code={query.error} text={text} retry={query.refresh} />;
  if (!query.data) return <p role="status">{text.loading}</p>;
  const result = query.data;
  const textProject = isText ?? isTextTask(result.task_type);
  const isClassification = result.task_type === 'image_classification' || result.task_type === 'text_classification';
  const isSpan = result.task_type === 'span_annotation';
  return <div className="dataset-layout">
    <section className="panel dataset-panel export-options">
      <div className="dataset-section-heading"><p className={result.ready ? 'success-text' : 'error-text'}>{result.ready ? data.exportReady : data.exportBlocked}</p>
        <button type="button" disabled={busy} onClick={() => { setError(''); setDownloaded(false); query.refresh(); }}>{text.retry}</button></div>
      <p className="muted">{data.exportHint}</p>
      <div className="export-actions"><label className="field">{data.exportFormat}<select value={selectedFormat} onChange={(event) => {
        setFormat(event.target.value as ExportFormat); setDownloaded(false);
      }} disabled={busy}>
        {availableFormats.map((item) => <option key={item} value={item}>{data.formatLabels[item]}</option>)}
      </select></label>
      <button className="primary" type="button" onClick={download} disabled={!result.ready || busy}>{busy ? data.running : data.download}</button></div>
      {error && <p role="alert" className="error">{errorMessage(text, error)}</p>}
      {downloaded && <p role="status" className="success-text">{data.downloaded}</p>}
    </section>
    <Metrics items={[
      [textProject ? data.includedTexts : data.included, result.images],
      isSpan
        ? [data.totalSpans, result.spans ?? 0]
        : isClassification
          ? [textProject ? data.classifiedTexts : data.classifiedImages, result.classified ?? (result.images - result.negative)]
          : [data.totalBoxes, result.boxes],
      [data.classes, result.classes],
      [data.negative, result.negative],
    ]} />
    <section className="panel dataset-panel"><h2>{data.splitDistribution}</h2><SplitDistribution counts={result.splits} text={text} data={data} /></section>
    <section className="panel dataset-panel"><h2>{data.excluded} ({result.excluded.length})</h2>
      {result.excluded.length === 0 ? <p className="muted">{data.noExcluded}</p> : <PagedRows rows={result.excluded} text={text} data={data}>{(rows) =>
        <div className="dataset-table-wrap"><table className="dataset-table"><thead><tr>
          <th scope="col">{textProject ? data.textItem : data.image}</th><th scope="col">{data.reason}</th>
        </tr></thead><tbody>{rows.map((row) => <tr key={row.id}>
          <th scope="row"><ImageLink projectId={projectId} assetId={row.id} name={row.name} isText={textProject} /></th>
          <td>{row.reasons.map((reason) => issueText(data, reason)).join(' · ')}</td>
        </tr>)}</tbody></table></div>}
      </PagedRows>}
    </section>
    <Findings findings={result.findings} projectId={projectId} text={text} data={data} locale={locale} isText={textProject} template={template} />
  </div>;
}
