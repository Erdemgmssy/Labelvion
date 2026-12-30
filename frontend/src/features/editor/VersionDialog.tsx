import { assetPath } from '../../api/workspace';
import type { AnnotationContent, AssetDetail, Label } from '../../api/workspace';
import { Dialog } from '../../app/Dialog';
import { RequestError } from '../../app/RequestError';
import { useQuery } from '../../app/useQuery';
import type { EditorMessages } from '../../locales/editor';
import type { Messages } from '../../locales/messages';
import { labelColor } from './colors';

export function VersionDialog({ projectId, assetId, current, classes, close, chooseServer, chooseDraft, text, editor }: {
  projectId: string; assetId: string; current: AnnotationContent; classes: Label[]; close: () => void;
  chooseServer: (value: AssetDetail) => void; chooseDraft: (value: AssetDetail) => void; text: Messages; editor: EditorMessages;
}) {
  const server = useQuery<AssetDetail>(assetPath(projectId, assetId));
  const labels = new Map(classes.map((label) => [label.id, label]));

  function version(title: string, snapshot: AnnotationContent, revision?: number) {
    return <section className="version-card">
      <h3>{title}</h3>
      {revision !== undefined && <p>{editor.revision(revision)}</p>}
      <p>{editor.summaryStatus} · {text[snapshot.status]}<br />{editor.summarySplit} · {text[snapshot.split]}</p>
      {snapshot.classification_label_id !== undefined ? <p>{editor.assignedClass}: <strong>
        {snapshot.classification_label_id ? (labels.get(snapshot.classification_label_id)?.name ?? editor.unknownClass) : editor.noClassAssigned}
      </strong></p> : <>
      <p>{editor.boxesCount(snapshot.annotations.length)}</p>
      <ul>{snapshot.annotations.map((box) => <li key={box.id}>
        <span className="label-swatch" style={{ background: labelColor(box.label_id, labels.get(box.label_id)?.sort_order) }} />
        <strong>{labels.get(box.label_id)?.name ?? editor.unknownClass}</strong>
        <small>
          {box.points ? `${editor.shapePolygon} (${editor.verticesCount(box.points.length)}) · ` : ''}
          x {coordinate(box.x)} · y {coordinate(box.y)} · W {coordinate(box.width)} · H {coordinate(box.height)}
        </small>
      </li>)}</ul>
      </>}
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

export function coordinate(value: number): string {
  return Number(value.toFixed(3)).toString();
}
