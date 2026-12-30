import { textPath } from '../../api/workspace';
import type { Label, Project, TextAnnotationContent, TextItemDetail } from '../../api/workspace';
import { Dialog } from '../../app/Dialog';
import { RequestError } from '../../app/RequestError';
import { useQuery } from '../../app/useQuery';
import type { EditorMessages } from '../../locales/editor';
import type { Locale, Messages } from '../../locales/messages';
import { displayLabelName, textMessages } from '../../locales/text';
import { labelColor } from '../editor/colors';

export function TextVersionDialog({ project, textId, current, classes, close, chooseServer, chooseDraft, text, editor, locale }: {
  project: Project; textId: string; current: TextAnnotationContent; classes: Label[]; close: () => void;
  chooseServer: (value: TextItemDetail) => void; chooseDraft: (value: TextItemDetail) => void;
  text: Messages; editor: EditorMessages; locale: Locale;
}) {
  const t = textMessages[locale];
  const server = useQuery<TextItemDetail>(textPath(project.id, textId));
  const labels = new Map(classes.map((label) => [label.id, label]));
  const isSpan = project.task_type === 'span_annotation';

  function version(title: string, snapshot: TextAnnotationContent, revision?: number) {
    const assigned = snapshot.classification_label_id ? labels.get(snapshot.classification_label_id) : undefined;
    return <section className="version-card">
      <h3>{title}</h3>
      {revision !== undefined && <p>{editor.revision(revision)}</p>}
      <p>{editor.summaryStatus} · {text[snapshot.status]}<br />{editor.summarySplit} · {text[snapshot.split]}</p>
      {isSpan ? <>
        <p>{t.spansCount(snapshot.spans.length)}</p>
        <ul>{snapshot.spans.map((span) => <li key={span.id}>
          <span className="label-swatch" style={{ background: labelColor(span.label_id, labels.get(span.label_id)?.sort_order) }} />
          <strong>{labels.has(span.label_id) ? displayLabelName(labels.get(span.label_id)!.name, locale, project.template) : editor.unknownClass}</strong>
          <small>[{span.start}, {span.end})</small>
        </li>)}</ul>
      </> : <p>{t.assignedClass}: <strong>
        {assigned ? displayLabelName(assigned.name, locale, project.template) : t.noClassAssigned}
      </strong></p>}
    </section>;
  }

  return <Dialog title={editor.conflictHeading} close={close} closeText={text.close} wide>
    <p className="muted">{editor.conflictDescription}</p>
    {server.loading && <p role="status">{text.loading}</p>}
    {server.error && <RequestError code={server.error} text={text} retry={server.refresh} />}
    <div className="version-grid">
      {server.data && version(editor.serverVersion, server.data, server.data.revision)}
      {version(editor.localVersion, current)}
    </div>
    {server.data && <div className="actions editor-dialog-actions">
      <button type="button" onClick={() => chooseServer(server.data!)}>{editor.useServer}</button>
      <button className="primary" type="button" onClick={() => chooseDraft(server.data!)}>{editor.useDraft}</button>
    </div>}
  </Dialog>;
}
