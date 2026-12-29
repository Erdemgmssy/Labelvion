import { useState } from 'react';
import type { FormEvent } from 'react';
import { errorCode, projectPath, projectsPath, write } from '../api/workspace';
import type { Project } from '../api/workspace';
import { Dialog } from '../app/Dialog';
import { RequestError } from '../app/RequestError';
import { useQuery } from '../app/useQuery';
import { errorMessage } from '../locales/messages';
import type { Locale, Messages } from '../locales/messages';
import { editorMessages } from '../locales/editor';
import { Gallery } from './Gallery';
import { Labels } from './Labels';
import type { GalleryContext } from './editor/navigation';

export function ProjectList({ text, locale }: { text: Messages; locale: Locale }) {
  const projects = useQuery<Project[]>(projectsPath);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');

  function close() { if (!saving) setCreating(false); }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSaving(true);
    setError('');
    try {
      const project = await write<Project>(projectsPath, 'POST', name);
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
        <button className="primary" type="button" onClick={() => { setName(''); setError(''); setCreating(true); }}>
          <span aria-hidden="true">＋</span> {text.newProject}
        </button>
      </div>
      {projects.loading && <p role="status">{text.loading}</p>}
      {projects.error && <RequestError code={projects.error} text={text} retry={projects.refresh} />}
      {projects.data?.length === 0 && <div className="empty"><h2>{text.noProjects}</h2><p>{text.noProjectsHint}</p></div>}
      <div className="project-grid">
        {projects.data?.map((project) => (
          <a className="project-card" href={`#/projects/${project.id}`} key={project.id}>
            <span className="project-symbol" aria-hidden="true">▦</span><span className="project-arrow" aria-hidden="true">↗</span>
            <h2>{project.name}</h2><p>{text.objectDetection}</p>
            <span className="project-progress"><span>{text.totalImages(project.image_count)}</span>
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
          {error && <p className="error" role="alert">{errorMessage(text, error)}</p>}
          <div className="actions"><button type="button" onClick={close} disabled={saving}>{text.cancel}</button><button className="primary" disabled={saving}>{text.createProject}</button></div>
        </form>
      </Dialog>}
    </>
  );
}

export function ProjectDetail({ id, text, locale, context }: { id: string; text: Messages; locale: Locale; context: GalleryContext }) {
  const project = useQuery<Project>(projectPath(id));
  const [tab, setTab] = useState<'gallery' | 'classes'>('gallery');
  return (
    <>
      <a className="back-link" href="#/projects">← {text.backToProjects}</a>
      {project.loading && <p role="status">{text.loading}</p>}
      {project.error && <RequestError code={project.error} text={text} retry={project.refresh} />}
      {project.data && <>
        <div className="page-heading detail-heading"><div><h1>{project.data.name}</h1><p>{text.objectDetection}</p></div></div>
        <nav className="project-nav" aria-label={project.data.name}>
          <button type="button" aria-pressed={tab === 'gallery'} onClick={() => setTab('gallery')}>{text.gallery}</button>
          <button type="button" aria-pressed={tab === 'classes'} onClick={() => setTab('classes')}>{text.classes}</button>
        </nav>
        <div hidden={tab !== 'gallery'}><Gallery projectId={id} text={text} editor={editorMessages[locale]} context={context} /></div>
        {tab === 'classes' && <Labels projectId={id} text={text} />}
      </>}
    </>
  );
}
