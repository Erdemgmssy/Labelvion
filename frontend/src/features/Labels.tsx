import { useState } from 'react';
import type { FormEvent } from 'react';
import { errorCode, projectPath, write } from '../api/workspace';
import type { Label } from '../api/workspace';
import { Dialog } from '../app/Dialog';
import { RequestError } from '../app/RequestError';
import { useQuery } from '../app/useQuery';
import { errorMessage } from '../locales/messages';
import type { Locale, Messages } from '../locales/messages';
import { displayLabelName } from '../locales/text';
import { labelColor } from './editor/colors';

export function Labels({ projectId, text, locale = 'tr', template }: { projectId: string; text: Messages; locale?: Locale; template?: string | null }) {
  const url = `${projectPath(projectId)}/labels`;
  const labels = useQuery<Label[]>(url);
  const [name, setName] = useState('');
  const [editingName, setEditingName] = useState('');
  const [active, setActive] = useState<{ mode: 'rename' | 'delete'; label: Label }>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      if (!active) {
        await write<Label>(url, 'POST', name);
        setName('');
      } else {
        const labelUrl = `${url}/${encodeURIComponent(active.label.id)}`;
        if (active.mode === 'rename') await write<Label>(labelUrl, 'PATCH', editingName);
        else await write<void>(labelUrl, 'DELETE');
        setActive(undefined);
      }
      labels.refresh();
    } catch (failure) {
      setError(errorCode(failure));
    } finally {
      setBusy(false);
    }
  }

  function close() { if (!busy) { setActive(undefined); setError(''); } }

  return (
    <section className="panel classes-panel" aria-label={text.classes}>
      <form onSubmit={submit} className="add-class">
        <label className="field">{text.className}<input required maxLength={120} value={name} onChange={(event) => setName(event.target.value)} /></label>
        <button className="primary" disabled={busy}>{text.addClass}</button>
      </form>
      {!active && error && <p className="error" role="alert">{errorMessage(text, error)}</p>}
      {labels.loading && <p role="status">{text.loading}</p>}
      {labels.error && <RequestError code={labels.error} text={text} retry={labels.refresh} />}
      {labels.data?.length === 0 && <div className="empty plain"><h2>{text.noClasses}</h2><p>{text.noClassesHint}</p></div>}
      <ul className="class-list">
        {labels.data?.map((label) => (
          <li key={label.id}>
            <span className="class-name"><span className="class-dot" style={{ background: labelColor(label.id, label.sort_order) }} aria-hidden="true" />
              {displayLabelName(label.name, locale, template)}</span>
            <div className="actions">
              <button type="button" disabled={busy} onClick={() => { setError(''); setEditingName(label.name); setActive({ mode: 'rename', label }); }}>{text.rename}</button>
              <button className="danger-text" type="button" disabled={busy} onClick={() => { setError(''); setActive({ mode: 'delete', label }); }}>{text.delete}</button>
            </div>
          </li>
        ))}
      </ul>
      {active && <Dialog title={active.mode === 'rename' ? text.rename : text.deleteClass} close={close} closeText={text.close}>
        <form onSubmit={submit} className="dialog-form">
          {active.mode === 'rename'
            ? <label className="field">{text.className}<input autoFocus required maxLength={120} value={editingName} onChange={(event) => setEditingName(event.target.value)} /></label>
            : <p>{text.deletionHint(active.label.name)}</p>}
          {error && <p className="error" role="alert">{errorMessage(text, error)}</p>}
          <div className="actions"><button type="button" onClick={close} disabled={busy}>{text.cancel}</button><button className={active.mode === 'rename' ? 'primary' : 'danger'} disabled={busy}>{active.mode === 'rename' ? text.save : text.delete}</button></div>
        </form>
      </Dialog>}
    </section>
  );
}
