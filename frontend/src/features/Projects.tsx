import { useState } from 'react';
import type { FormEvent } from 'react';
import { errorCode, isTextTask, projectPath, projectsPath, write } from '../api/workspace';
import type { Project, ProjectTemplate, TaskType } from '../api/workspace';
import { Dialog } from '../app/Dialog';
import { RequestError } from '../app/RequestError';
import { useQuery } from '../app/useQuery';
import { errorMessage } from '../locales/messages';
import type { Locale, Messages } from '../locales/messages';
import { editorMessages } from '../locales/editor';
import { datasetMessages } from '../locales/dataset';
import { importMessages } from '../locales/datasetImport';
import { Gallery } from './Gallery';
import { Labels } from './Labels';
import { TextList } from './text/TextList';
import type { GalleryContext } from './editor/navigation';
import { Quality, Statistics } from './dataset/Statistics';
import { Split } from './dataset/Split';
import { Export } from './dataset/Export';
import { Import } from './dataset/Import';
import './dataset/dataset.css';

function taskLabel(project: Project, text: Messages): string {
  if (project.template === 'sentiment_analysis') return text.sentimentAnalysis;
  if (project.task_type === 'image_classification') return text.imageClassification;
  if (project.task_type === 'text_classification') return text.textClassification;
  if (project.task_type === 'span_annotation') return text.spanAnnotation;
  return text.objectDetection;
}

type ProjectChoice = TaskType | 'sentiment_analysis';

function taskSymbol(project: Project): string {
  if (project.template === 'sentiment_analysis') return '☺';
  if (project.task_type === 'image_classification') return '⊞';
  if (project.task_type === 'text_classification') return '¶';
  if (project.task_type === 'span_annotation') return '✎';
  return '▦';
}

export function ProjectList({ text, locale }: { text: Messages; locale: Locale }) {
  const projects = useQuery<Project[]>(projectsPath);
  const [creating, setCreating] = useState(false);
  const [importing, setImporting] = useState(false);
  const [name, setName] = useState('');
  const [choice, setChoice] = useState<ProjectChoice>('object_detection');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  function close() { if (!saving) setCreating(false); }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError('');
    try {
      const body: { name: string; task_type: TaskType; template?: ProjectTemplate } = choice === 'sentiment_analysis'
        ? { name, task_type: 'text_classification', template: 'sentiment_analysis' }
        : { name, task_type: choice };
      const project = await write<Project>(projectsPath, 'POST', body);
      setCreating(false);
      window.location.hash = `/projects/${project.id}`;
    } catch (failure) {
      setError(errorCode(failure));
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <div className="page-heading">
        <div><h1>{text.projects}</h1>{projects.data && <p>{text.projectCount(projects.data.length)}</p>}</div>
        <div className="actions project-actions">
          <button type="button" onClick={() => setImporting(true)}>{importMessages[locale].title}</button>
          <button className="primary" type="button" onClick={() => { setName(''); setChoice('object_detection'); setError(''); setCreating(true); }}>
            <span aria-hidden="true">＋</span> {text.newProject}
          </button>
        </div>
      </div>
      {projects.loading && <p role="status">{text.loading}</p>}
      {projects.error && <RequestError code={projects.error} text={text} retry={projects.refresh} />}
      {projects.data?.length === 0 && <div className="empty"><h2>{text.noProjects}</h2><p>{text.noProjectsHint}</p></div>}
      <div className="project-grid">
        {projects.data?.map((project) => (
          <a className="project-card" href={`#/projects/${project.id}`} key={project.id}>
            <span className="project-symbol" aria-hidden="true">{taskSymbol(project)}</span><span className="project-arrow" aria-hidden="true">↗</span>
            <h2>{project.name}</h2><p>{taskLabel(project, text)}</p>
            <span className="project-progress"><span>{isTextTask(project.task_type) ? text.totalTexts(project.image_count) : text.totalImages(project.image_count)}</span>
              <span>{editorMessages[locale].projectListCompletion(project.completed_count, project.image_count)}</span></span>
            <progress aria-label={editorMessages[locale].progress(project.completed_count, project.image_count)}
              max={Math.max(project.image_count, 1)} value={project.completed_count} />
            <span className="created">{text.opened} · {new Intl.DateTimeFormat(locale, { dateStyle: 'medium' }).format(new Date(project.created_at))}</span>
          </a>
        ))}
      </div>
      {creating && <Dialog title={text.newProject} close={close} closeText={text.close}>
        <p className="muted">{text.newProjectIntro}</p>
        <form onSubmit={create} className="dialog-form">
          <label className="field">{text.projectName}<input autoFocus required maxLength={120} value={name} onChange={(event) => setName(event.target.value)} /></label>
          <label className="field">{text.taskType}<select value={choice} onChange={(event) => setChoice(event.target.value as ProjectChoice)}>
            <option value="object_detection">{text.objectDetection}</option>
            <option value="image_classification">{text.imageClassification}</option>
            <option value="text_classification">{text.textClassification}</option>
            <option value="sentiment_analysis">{text.sentimentAnalysis}</option>
            <option value="span_annotation">{text.spanAnnotation}</option>
          </select></label>
          {error && <p className="error" role="alert">{errorMessage(text, error)}</p>}
          <div className="actions"><button type="button" onClick={close} disabled={saving}>{text.cancel}</button><button className="primary" disabled={saving}>{text.createProject}</button></div>
        </form>
      </Dialog>}
      {importing && <Import text={text} locale={locale} close={() => setImporting(false)} />}
    </>
  );
}

export function ProjectDetail({ id, text, locale, context }: { id: string; text: Messages; locale: Locale; context: GalleryContext }) {
  const project = useQuery<Project>(projectPath(id));
  const [tab, setTab] = useState<'gallery' | 'classes' | 'statistics' | 'split' | 'quality' | 'export'>('gallery');
  const [splitRevision, setSplitRevision] = useState(0);
  const data = datasetMessages[locale];
  const isText = isTextTask(project.data?.task_type);
  const tabs = { gallery: isText ? text.texts : text.gallery, classes: text.classes, statistics: data.statistics, split: data.split, quality: data.quality, export: data.export };
  const props = { projectId: id, text, data, locale, isText, template: project.data?.template };
  return (
    <>
      <a className="back-link" href="#/projects">← {text.backToProjects}</a>
      {project.loading && <p role="status">{text.loading}</p>}
      {project.error && <RequestError code={project.error} text={text} retry={project.refresh} />}
      {project.data && <>
        <div className="page-heading detail-heading"><div><h1>{project.data.name}</h1><p>{taskLabel(project.data, text)}</p></div></div>
        <nav className="project-nav" aria-label={project.data.name}>
          {(Object.keys(tabs) as (keyof typeof tabs)[]).map((key) => <button type="button" key={key}
            aria-pressed={tab === key} onClick={() => {
              if (key === 'gallery' && tab === 'classes') setSplitRevision((value) => value + 1);
              setTab(key);
            }}>{tabs[key]}</button>)}
        </nav>
        <div hidden={tab !== 'gallery'}>
          {isText
            ? <TextList project={project.data} text={text} locale={locale} context={context} splitRevision={splitRevision} />
            : <Gallery projectId={id} taskType={project.data.task_type} locale={locale} text={text} editor={editorMessages[locale]} context={context} splitRevision={splitRevision} />}
        </div>
        {tab === 'classes' && <Labels projectId={id} text={text} locale={locale} template={project.data.template} />}
        {tab === 'statistics' && <Statistics {...props} />}
        {tab === 'split' && <Split {...props} onApplied={() => setSplitRevision((value) => value + 1)} />}
        {tab === 'quality' && <Quality {...props} />}
        {tab === 'export' && <Export {...props} />}
      </>}
    </>
  );
}
