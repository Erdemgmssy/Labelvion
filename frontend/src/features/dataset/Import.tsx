import { useState } from 'react';
import type { FormEvent } from 'react';
import { errorCode, importDataset } from '../../api/workspace';
import type { AssetSplit, DatasetImportPreview, ImportFormat } from '../../api/workspace';
import { Dialog } from '../../app/Dialog';
import { datasetMessages } from '../../locales/dataset';
import { importMessages } from '../../locales/datasetImport';
import { errorMessage } from '../../locales/messages';
import type { Locale, Messages } from '../../locales/messages';

const splits: AssetSplit[] = ['train', 'val', 'test', 'unassigned'];

export function Import({ text, locale, close }: { text: Messages; locale: Locale; close: () => void }) {
  const copy = importMessages[locale];
  const data = datasetMessages[locale];
  const [format, setFormat] = useState<ImportFormat>('yolo');
  const [archive, setArchive] = useState<File>();
  const [name, setName] = useState('');
  const [preview, setPreview] = useState<DatasetImportPreview>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  function changed() { setPreview(undefined); setError(''); }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!archive || busy) return;
    setBusy(true);
    setError('');
    try {
      if (preview) {
        const project = await importDataset(format, name, archive, preview.token);
        close();
        window.location.hash = `/projects/${project.id}`;
      } else {
        setPreview(await importDataset(format, name, archive));
      }
    } catch (failure) {
      const code = errorCode(failure);
      if (code === 'import_preview_changed') setPreview(undefined);
      setError(code);
    } finally {
      setBusy(false);
    }
  }

  return <Dialog title={copy.title} close={() => { if (!busy) close(); }} closeText={text.close} wide>
    <p className="muted">{copy.hint}</p>
    <form className="dialog-form" onSubmit={submit}>
      <label className="field">{text.projectName}<input required maxLength={120} value={name} disabled={busy}
        onChange={(event) => { setName(event.target.value); changed(); }} /></label>
      <label className="field">{copy.format}<select value={format} disabled={busy}
        onChange={(event) => { setFormat(event.target.value as ImportFormat); changed(); }}>
        <option value="yolo">YOLO Detection</option>
        <option value="coco">COCO Detection</option>
      </select></label>
      <label className="field">{copy.file}<input type="file" accept=".zip,application/zip" required disabled={busy}
        onChange={(event) => { setArchive(event.target.files?.[0]); changed(); }} /></label>
      {error && <p role="alert" className="error">{errorMessage(text, error)}</p>}
      {busy && <p role="status">{preview ? copy.importing : copy.checking}</p>}
      {preview && <section className="dataset-panel">
        {!busy && <p className="success-text" role="status">{copy.ready}</p>}
        <dl className="dataset-metrics">
          {[[data.totalImages, preview.images], [data.totalBoxes, preview.boxes], [data.negative, preview.negative]].map(([label, count]) =>
            <div key={label}><dt>{label}</dt><dd>{count}</dd></div>)}
        </dl>
        <p>{data.classes} ({preview.labels.length}){preview.labels.length > 0 && ` · ${preview.labels.join(', ')}`}</p>
        <ul>{splits.map((split) => <li key={split}>{text[split]} · {preview.splits[split] ?? 0}</li>)}</ul>
      </section>}
      <div className="actions">
        <button type="button" disabled={busy} onClick={close}>{text.cancel}</button>
        <button className="primary" disabled={busy}>{preview ? copy.apply : copy.preview}</button>
      </div>
    </form>
  </Dialog>;
}
