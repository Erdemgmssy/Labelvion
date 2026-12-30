import { useState } from 'react';
import type { ReactNode } from 'react';
import type { Finding, Severity } from '../../api/dataset';
import type { AssetSplit } from '../../api/workspace';
import type { DatasetMessages } from '../../locales/dataset';
import type { Locale, Messages } from '../../locales/messages';
import { galleryRoute, textRoute } from '../editor/navigation';
import { displayLabelName } from '../../locales/text';

export const splitKeys = ['train', 'val', 'test', 'unassigned'] as const;
export const severityKeys = ['error', 'warning', 'info'] as const;
const severityText = { error: 'errors', warning: 'warnings', info: 'information' } as const;

export interface DatasetProps {
  projectId: string;
  text: Messages;
  data: DatasetMessages;
  locale?: Locale;
  isText?: boolean;
  template?: string | null;
}

export function number(value: number, locale?: Locale): string {
  return new Intl.NumberFormat(locale).format(value);
}

export function issueText(data: DatasetMessages, code: string): string {
  return Object.hasOwn(data.issue, code) ? data.issue[code as keyof DatasetMessages['issue']] : code;
}

export function Metrics({ items }: { items: ReadonlyArray<readonly [string, number | string]> }) {
  return <dl className="dataset-metrics">{items.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>;
}

export function Distribution({ items, label }: { items: { name: string; count: number; tone: string }[]; label: string }) {
  const total = items.reduce((sum, item) => sum + item.count, 0);
  return <div className="distribution">
    <div className="distribution-track" aria-hidden="true">{items.filter((item) => item.count > 0).map((item) =>
      <span key={item.tone} className={`dataset-tone-${item.tone}`} style={{ flexGrow: item.count }} />)}</div>
    <ul className="distribution-legend" aria-label={label}>{items.map((item) => <li key={item.tone}>
      <span className={`dataset-swatch dataset-tone-${item.tone}`} aria-hidden="true" />
      <span>{item.name}</span><strong>{number(item.count)}</strong>{total > 0 && <span className="muted">{Math.round(item.count * 100 / total)}%</span>}
    </li>)}</ul>
  </div>;
}

export function SplitDistribution({ counts, text, data }: {
  counts: Partial<Record<AssetSplit, number>>; text: Messages; data: DatasetMessages;
}) {
  return <Distribution label={data.splitDistribution} items={splitKeys.filter((key) => counts[key] !== undefined)
    .map((key) => ({ name: text[key], count: counts[key] ?? 0, tone: key }))} />;
}

export function PagedRows<T>({ rows, text, data, children }: { rows: T[]; text: Messages; data: DatasetMessages; children: (rows: T[]) => ReactNode }) {
  const [page, setPage] = useState(1);
  const perPage = 20;
  const total = Math.max(1, Math.ceil(rows.length / perPage));
  const visible = Math.min(page, total);
  return <>{children(rows.slice((visible - 1) * perPage, visible * perPage))}
    {total > 1 && <div className="pagination"><button type="button" disabled={visible === 1} onClick={() => setPage(visible - 1)}>{text.previous}</button>
      <span>{data.pageOf(visible, total)}</span><button type="button" disabled={visible === total} onClick={() => setPage(visible + 1)}>{text.next}</button></div>}
  </>;
}

export function ImageLink({ projectId, assetId, name, isText }: { projectId: string; assetId: string; name: string; isText?: boolean }) {
  const href = isText ? textRoute(projectId, { status: '', split: '', page: 1 }, assetId) : galleryRoute(projectId, { status: '', split: '', page: 1 }, assetId);
  return <a className="dataset-image-link" href={href}>{name}</a>;
}

export function Findings({ findings, projectId, text, data, locale = 'tr', isText, template }: DatasetProps & { findings: Finding[] }) {
  const [severity, setSeverity] = useState<'all' | Severity>('all');
  const sorted = severity === 'all' ? severityKeys.flatMap((key) => findings.filter((item) => item.severity === key))
    : findings.filter((item) => item.severity === severity);
  return <section className="panel dataset-panel" aria-label={data.findings}>
    <div className="dataset-section-heading"><h2>{data.findings}</h2>
      <label className="dataset-inline-field">{data.severity}<select value={severity} onChange={(event) => setSeverity(event.target.value as typeof severity)}>
        <option value="all">{data.allFindings}</option>{severityKeys.map((item) => <option key={item} value={item}>{data[severityText[item]]}</option>)}
      </select></label>
    </div>
    {sorted.length === 0 ? <p className="muted">{data.noFindings}</p> : <PagedRows key={severity} rows={sorted} text={text} data={data}>{(entries) =>
      <ul className="dataset-findings">{entries.map((item, index) => <li key={`${item.code}:${item.asset_id ?? '-'}:${item.related_asset_id ?? '-'}:${item.label_id ?? '-'}:${index}`}>
        <span className={`editor-badge dataset-severity-${item.severity}`}>{data[severityText[item.severity]]}</span>
        <div><strong>{issueText(data, item.code)}{item.count > 1 ? ` (${number(item.count)})` : ''}</strong>
          {(item.asset_id && item.name) && <span className="dataset-finding-links">
            <ImageLink projectId={projectId} assetId={item.asset_id} name={item.name} isText={isText} />
            {item.related_asset_id && item.related_name && <> · <ImageLink projectId={projectId} assetId={item.related_asset_id} name={item.related_name} isText={isText} /></>}
          </span>}
          {item.label_name && <span className="muted">{data.className}: {displayLabelName(item.label_name, locale, template)}{item.detail ? ` (${item.detail})` : ''}</span>}
          {!item.label_name && item.detail && <span className="muted">{item.detail}</span>}</div>
        {item.blocks_export && <span className="dataset-blocker">{data.blockers}</span>}
      </li>)}</ul>}
    </PagedRows>}
  </section>;
}
