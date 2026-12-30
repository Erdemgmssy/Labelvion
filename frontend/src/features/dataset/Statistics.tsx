import type { DatasetQuality, DatasetStatistics } from '../../api/dataset';
import { isTextTask, projectPath } from '../../api/workspace';
import { RequestError } from '../../app/RequestError';
import { useQuery } from '../../app/useQuery';
import { displayLabelName } from '../../locales/text';
import { Distribution, Findings, ImageLink, Metrics, PagedRows, SplitDistribution, number } from './Report';
import type { DatasetProps } from './Report';

export function Statistics({ projectId, text, data, locale = 'tr', template }: DatasetProps) {
  const query = useQuery<DatasetStatistics>(`${projectPath(projectId)}/statistics`);
  if (query.error) return <RequestError code={query.error} text={text} retry={query.refresh} />;
  if (!query.data) return <p role="status">{text.loading}</p>;
  const stats = query.data;
  const textProject = isTextTask(stats.task_type);
  const isClassification = stats.task_type === 'image_classification' || stats.task_type === 'text_classification';
  const isSpan = stats.task_type === 'span_annotation';
  const effectiveTemplate = stats.template ?? template;
  const largest = stats.classes.reduce((max, item) => Math.max(max, isClassification ? item.images : item.objects), 1);
  return <div className="dataset-layout">
    <Metrics items={[
      [textProject ? data.totalTexts : data.totalImages, number(stats.total_items ?? stats.total_images)],
      [data.labeled, number(stats.labeled)],
      [data.pending, number(stats.pending)],
      [data.negative, number(stats.negative)],
      isSpan
        ? [data.totalSpans, number(stats.total_spans ?? 0)]
        : isClassification
          ? [textProject ? data.classifiedTexts : data.classifiedImages, number(stats.total_classifications ?? stats.labeled)]
          : [data.totalBoxes, number(stats.total_boxes)],
      [data.classes, number(stats.class_count)],
      [data.completion, `${number(stats.completion)}%`],
    ]} />
    <div className="dataset-two-column">
      <section className="panel dataset-panel"><h2>{data.progress}</h2><Distribution label={data.progress} items={[
        { name: data.labeled, count: stats.labeled, tone: 'labeled' },
        { name: data.pending, count: stats.pending, tone: 'pending' },
        { name: data.negative, count: stats.negative, tone: 'negative' },
      ]} /></section>
      <section className="panel dataset-panel"><h2>{data.splitDistribution}</h2><SplitDistribution counts={stats.splits} text={text} data={data} /></section>
    </div>
    <section className="panel dataset-panel"><h2>{data.classDistribution}</h2>
      {stats.classes.length === 0 ? <p className="muted">{data.noClasses}</p> :
        <div className="dataset-table-wrap"><table className="dataset-table"><thead><tr>
          <th scope="col">{data.className}</th>
          {!isClassification && <th scope="col">{isSpan ? data.spanCount : data.objectCount}</th>}
          <th scope="col">{textProject ? data.textCount : data.imageCount}</th>
        </tr></thead><tbody>{stats.classes.map((item) => <tr key={item.id}>
          <th scope="row">{displayLabelName(item.name, locale, effectiveTemplate)}</th>
          {!isClassification && <td><div className="distribution-cell">
            <span>{number(item.objects)}</span><span className="distribution-mini" aria-hidden="true"><span style={{ width: `${100 * item.objects / largest}%` }} /></span>
          </div></td>}
          <td>{isClassification ? <div className="distribution-cell">
            <span>{number(item.images)}</span><span className="distribution-mini" aria-hidden="true"><span style={{ width: `${100 * item.images / largest}%` }} /></span>
          </div> : number(item.images)}</td>
        </tr>)}</tbody></table></div>}
    </section>
  </div>;
}

export function Quality({ projectId, text, data, locale = 'tr', isText, template }: DatasetProps) {
  const query = useQuery<DatasetQuality>(`${projectPath(projectId)}/quality`);
  if (query.error) return <RequestError code={query.error} text={text} retry={query.refresh} />;
  if (!query.data) return <p role="status">{text.loading}</p>;
  const result = query.data;
  const pairs = result.similar_pairs ?? [];
  const summary = result.summary;
  return <div className="dataset-layout">
    <Metrics items={[
      [data.errors, result.findings.filter((item) => item.severity === 'error').length],
      [data.warnings, result.findings.filter((item) => item.severity === 'warning').length],
      [data.information, result.findings.filter((item) => item.severity === 'info').length],
      ...(summary ? [
        [data.similarPairs, summary.similar_pairs] as const,
        [data.crossSplitLeaks, summary.cross_split_leaks] as const,
        [data.imbalancedClasses, summary.imbalanced_classes] as const,
        [data.inconsistentAnnotations, summary.inconsistent_annotations] as const,
      ] : []),
    ]} />
    <p className="muted">{data.qualityHint}</p>
    {pairs.length > 0 && <section className="panel dataset-panel">
      <h2>{data.similarImagesHeading} ({number(pairs.length)})</h2>
      <PagedRows rows={pairs} text={text} data={data}>{(rows) =>
        <div className="dataset-table-wrap"><table className="dataset-table"><thead><tr>
          <th scope="col">{data.image}</th><th scope="col">{data.relatedImage}</th>
          <th scope="col">{data.similarityScore}</th><th scope="col">{data.leakageRisk}</th>
        </tr></thead><tbody>{rows.map((pair) => <tr key={`${pair.asset_id}:${pair.related_asset_id}`}>
          <td><ImageLink projectId={projectId} assetId={pair.asset_id} name={pair.name} isText={isText} /> <span className="muted">({text[pair.split]})</span></td>
          <td><ImageLink projectId={projectId} assetId={pair.related_asset_id} name={pair.related_name} isText={isText} /> <span className="muted">({text[pair.related_split]})</span></td>
          <td>{pair.similarity.toFixed(1)}%</td>
          <td><span className={`editor-badge ${pair.cross_split ? 'dataset-severity-error' : 'dataset-severity-info'}`}>
            {pair.cross_split ? data.crossSplitBadge : data.sameSplitBadge}
          </span></td>
        </tr>)}</tbody></table></div>}
      </PagedRows>
    </section>}
    <Findings findings={result.findings} projectId={projectId} text={text} data={data} locale={locale} isText={isText} template={template} />
  </div>;
}
