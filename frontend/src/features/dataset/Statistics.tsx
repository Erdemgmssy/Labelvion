import type { DatasetQuality, DatasetStatistics } from '../../api/dataset';
import { projectPath } from '../../api/workspace';
import { RequestError } from '../../app/RequestError';
import { useQuery } from '../../app/useQuery';
import { Distribution, Findings, Metrics, SplitDistribution, number } from './Report';
import type { DatasetProps } from './Report';

export function Statistics({ projectId, text, data }: DatasetProps) {
  const query = useQuery<DatasetStatistics>(`${projectPath(projectId)}/statistics`);
  if (query.error) return <RequestError code={query.error} text={text} retry={query.refresh} />;
  if (!query.data) return <p role="status">{text.loading}</p>;
  const stats = query.data;
  const largest = stats.classes.reduce((max, item) => Math.max(max, item.objects), 1);
  return <div className="dataset-layout">
    <Metrics items={[[data.totalImages, number(stats.total_images)], [data.labeled, number(stats.labeled)],
      [data.pending, number(stats.pending)], [data.negative, number(stats.negative)], [data.totalBoxes, number(stats.total_boxes)],
      [data.classes, number(stats.class_count)], [data.completion, `${number(stats.completion)}%`]]} />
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
          <th scope="col">{data.className}</th><th scope="col">{data.objectCount}</th><th scope="col">{data.imageCount}</th>
        </tr></thead><tbody>{stats.classes.map((item) => <tr key={item.id}>
          <th scope="row">{item.name}</th><td><div className="distribution-cell">
            <span>{number(item.objects)}</span><span className="distribution-mini" aria-hidden="true"><span style={{ width: `${100 * item.objects / largest}%` }} /></span>
          </div></td><td>{number(item.images)}</td>
        </tr>)}</tbody></table></div>}
    </section>
  </div>;
}

export function Quality({ projectId, text, data }: DatasetProps) {
  const query = useQuery<DatasetQuality>(`${projectPath(projectId)}/quality`);
  if (query.error) return <RequestError code={query.error} text={text} retry={query.refresh} />;
  if (!query.data) return <p role="status">{text.loading}</p>;
  const result = query.data;
  return <div className="dataset-layout">
    <Metrics items={[[data.errors, result.findings.filter((item) => item.severity === 'error').length],
      [data.warnings, result.findings.filter((item) => item.severity === 'warning').length],
      [data.information, result.findings.filter((item) => item.severity === 'info').length]]} />
    <p className="muted">{data.qualityHint}</p>
    <Findings findings={result.findings} projectId={projectId} text={text} data={data} />
  </div>;
}
