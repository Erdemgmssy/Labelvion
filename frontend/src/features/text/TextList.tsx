import { useEffect, useState } from 'react';
import { projectPath, textQuery } from '../../api/workspace';
import type { Label, Project, TextItemPage } from '../../api/workspace';
import { RequestError } from '../../app/RequestError';
import { useQuery } from '../../app/useQuery';
import type { Locale, Messages } from '../../locales/messages';
import { textRoute } from '../editor/navigation';
import type { GalleryContext } from '../editor/navigation';

const statuses = ['pending', 'labeled', 'negative'] as const;
const splits = ['unassigned', 'train', 'val', 'test'] as const;

export function TextList({ project, text, context, splitRevision }: {
  project: Project; text: Messages; locale: Locale; context: GalleryContext; splitRevision: number;
}) {
  const [page, setPage] = useState(context.page);
  const [status, setStatus] = useState(context.status);
  const [split, setSplit] = useState(context.split);
  const [label, setLabel] = useState(context.label ?? '');
  const labels = useQuery<Label[]>(`${projectPath(project.id)}/labels`);
  const items = useQuery<TextItemPage>(textQuery(project.id, page, status, split, label));
  const pageCount = Math.max(1, Math.ceil((items.data?.total ?? 0) / (items.data?.page_size ?? 24)));

  useEffect(() => {
    if (splitRevision) { items.refresh(); labels.refresh(); }
  }, [splitRevision]);

  useEffect(() => {
    if (items.data && page > pageCount) setPage(pageCount);
  }, [items.data, page, pageCount]);

  return (
    <section className="gallery" aria-label={text.texts}>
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
            <option value="">{text.allClasses}</option>{labels.data?.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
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
              <span>{item.char_count} ch</span>
              <span>{text[item.split]}</span>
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
