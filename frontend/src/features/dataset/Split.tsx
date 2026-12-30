import { useEffect, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import type { SplitPlan, SplitSettings } from '../../api/dataset';
import { errorCode, projectPath, write } from '../../api/workspace';
import { Dialog } from '../../app/Dialog';
import { errorMessage } from '../../locales/messages';
import { ImageLink, Metrics, PagedRows, SplitDistribution } from './Report';
import type { DatasetProps } from './Report';

const fields = { train: 'trainRatio', val: 'valRatio', test: 'testRatio', seed: 'seed' } as const;
type Field = keyof typeof fields;
const defaults: Record<Field, string> = { train: '80', val: '20', test: '0', seed: '42' };

export function Split({ projectId, text, data, isText = false, onApplied }: DatasetProps & { onApplied: () => void }) {
  const endpoint = `${projectPath(projectId)}/splits`;
  const [inputs, setInputs] = useState(defaults);
  const [preview, setPreview] = useState<{ plan: SplitPlan; settings: SplitSettings }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [confirm, setConfirm] = useState(false);
  const [applied, setApplied] = useState(false);
  const active = useRef<AbortController | null>(null);

  useEffect(() => () => active.current?.abort(), []);

  async function calculate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    active.current?.abort();
    const request = new AbortController();
    active.current = request;
    const settings: SplitSettings = { train: Number(inputs.train), val: Number(inputs.val), test: Number(inputs.test), seed: Number(inputs.seed) };
    setBusy(true);
    setError('');
    setApplied(false);
    setPreview(undefined);
    try {
      const plan = await write<SplitPlan>(endpoint, 'POST', { ...settings, action: 'preview' }, request.signal);
      if (!request.signal.aborted) setPreview({ plan, settings });
    } catch (failure) {
      if (!request.signal.aborted) setError(errorCode(failure));
    } finally {
      if (!request.signal.aborted) setBusy(false);
    }
  }

  async function apply() {
    if (!preview || busy) return;
    const request = new AbortController();
    active.current = request;
    setBusy(true);
    setConfirm(false);
    setError('');
    try {
      await write<SplitPlan>(endpoint, 'POST', { ...preview.settings, action: 'apply', token: preview.plan.token }, request.signal);
      if (!request.signal.aborted) {
        setApplied(true);
        setPreview(undefined);
        onApplied();
      }
    } catch (failure) {
      if (!request.signal.aborted) {
        const code = errorCode(failure);
        if (code === 'split_preview_changed') setPreview(undefined);
        setError(code);
      }
    } finally {
      if (!request.signal.aborted) setBusy(false);
    }
  }

  return <div className="dataset-layout">
    <form className="panel dataset-panel" onSubmit={calculate} aria-label={data.split}>
      <p className="muted">{data.settingsHint}</p>
      <div className="split-fields">{(Object.keys(fields) as Field[]).map((field) => <label className="field" key={field}>
        {data[fields[field]]}
        <input type="number" min={field === 'train' || field === 'val' ? '.01' : '0'}
          max={field === 'seed' ? '4294967295' : '100'} step={field === 'seed' ? '1' : '.01'} required disabled={busy} value={inputs[field]}
          onChange={(event) => {
            setInputs((values) => ({ ...values, [field]: event.target.value }));
            setPreview(undefined); setApplied(false); setError('');
          }} />
      </label>)}</div>
      <div className="actions"><button className="primary" disabled={busy}>{data.calculate}</button></div>
    </form>
    {error && <p role="alert" className="error">{errorMessage(text, error)}</p>}
    {busy && <p role="status" className="muted">{data.running}</p>}
    {applied && <p role="status" className="success-text">{data.applied}</p>}
    {preview && <section className="panel dataset-panel split-preview" aria-label={data.plan}>
      <div className="dataset-section-heading"><h2>{data.plan}</h2><button className="primary" type="button" onClick={() => setConfirm(true)}
        disabled={busy || preview.plan.changes.length === 0}>{data.apply}</button></div>
      <Metrics items={[[data.eligible, preview.plan.eligible], [data.excludedPending, preview.plan.excluded], [data.reassign, preview.plan.reassigned]]} />
      <SplitDistribution counts={preview.plan.counts} text={text} data={data} />
      {preview.plan.changes.length === 0 ? <p className="muted">{data.noChanges}</p> : <>
        <h3>{data.changes}</h3>
        <PagedRows key={preview.plan.token} rows={preview.plan.changes} text={text} data={data}>{(rows) =>
          <div className="dataset-table-wrap"><table className="dataset-table"><thead><tr>
            <th scope="col">{isText ? data.textItem : data.image}</th><th scope="col">{data.before}</th><th scope="col">{data.after}</th>
          </tr></thead><tbody>{rows.map((row) => <tr key={row.id}>
            <th scope="row"><ImageLink projectId={projectId} assetId={row.id} name={row.name} isText={isText} /></th>
            <td>{text[row.previous]}</td><td>{text[row.next]}</td>
          </tr>)}</tbody></table></div>}
        </PagedRows>
      </>}
    </section>}
    {confirm && <Dialog title={data.confirm} closeText={text.close} close={() => setConfirm(false)}>
      <p>{data.confirmBody}</p><div className="actions editor-dialog-actions">
        <button type="button" onClick={() => setConfirm(false)}>{text.cancel}</button><button className="primary" type="button" onClick={apply}>{data.apply}</button>
      </div>
    </Dialog>}
  </div>;
}
