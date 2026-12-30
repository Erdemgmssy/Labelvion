import { useEffect, useRef, useState } from 'react';
import type { AiSuggestion, AiTaskType } from '../../api/ai';
import { assetMedia, assetPath, navigationPath, projectPath, write } from '../../api/workspace';
import type { Annotation, AnnotationContent, AssetDetail, AssetNavigation, Label, Project } from '../../api/workspace';
import { Dialog } from '../../app/Dialog';
import { RequestError } from '../../app/RequestError';
import { useQuery } from '../../app/useQuery';
import { AiAssistPanel } from '../ai/AiAssistPanel';
import { editorMessages } from '../../locales/editor';
import type { EditorMessages } from '../../locales/editor';
import { errorMessage } from '../../locales/messages';
import type { Locale, Messages } from '../../locales/messages';
import { labelColor } from './colors';
import { deleteDraftVersion, listDrafts, putDraft } from './drafts';
import type { Draft } from './drafts';
import { initialHistory, record, redo, undo } from './history';
import { galleryRoute } from './navigation';
import type { GalleryContext } from './navigation';
import { createSaveQueue } from './saveQueue';
import type { SaveState } from './saveQueue';
import { coordinate, VersionDialog } from './VersionDialog';
import { Viewport } from './Viewport';
import type { PolygonCommand, Tool, ViewCommand } from './Viewport';
import './editor.css';

interface EditorProps {
  projectId: string; assetId: string; context: GalleryContext; text: Messages; locale: Locale;
  navigationGuard: (check: (() => boolean) | null) => void;
}

export function Editor(props: EditorProps) {
  const asset = useQuery<AssetDetail>(assetPath(props.projectId, props.assetId));
  const project = useQuery<Project>(projectPath(props.projectId));
  const labels = useQuery<Label[]>(`${projectPath(props.projectId)}/labels`);
  const error = asset.error || project.error || labels.error;
  if (error) return <RequestError code={error} text={props.text} retry={() => { asset.refresh(); project.refresh(); labels.refresh(); }} />;
  if (!asset.data || !project.data || !labels.data) return <p role="status">{props.text.loading}</p>;
  return <EditorSession {...props} initial={asset.data} initialProject={project.data} classes={labels.data} />;
}

function contentOf(detail: AssetDetail): AnnotationContent {
  return {
    annotations: detail.annotations,
    ...(detail.classification_label_id !== undefined ? { classification_label_id: detail.classification_label_id } : {}),
    status: detail.status,
    split: detail.split,
  };
}

function EditorSession({ projectId, assetId, context, text, locale, navigationGuard, initial, initialProject, classes }: EditorProps & {
  initial: AssetDetail; initialProject: Project; classes: Label[];
}) {
  const editor = editorMessages[locale];
  const navigation = useQuery<AssetNavigation>(navigationPath(projectId, assetId, context.status, context.split, context.label ?? ''));
  const [project, setProject] = useState(initialProject);
  const [history, setHistory] = useState(() => initialHistory(contentOf(initial)));
  const historyRef = useRef(history);
  const [state, setState] = useState<SaveState>({ revision: initial.revision, phase: 'unchanged', dirty: false });
  const stateRef = useRef(state);
  const queue = useRef<ReturnType<typeof createSaveQueue> | null>(null);
  const [editId] = useState(() => crypto.randomUUID());
  const inherited = useRef<Draft | null>(null);
  const latestDraft = useRef<Draft | null>(null);
  const writes = useRef(Promise.resolve());
  const persisted = useRef(false);
  const mounted = useRef(false);
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [storageWarning, setStorageWarning] = useState(false);
  const isClassification = project.task_type === 'image_classification';
  const [selected, setSelected] = useState('');
  const [activeClass, setActiveClass] = useState(classes[0]?.id ?? '');
  const [tool, setTool] = useState<Tool>(() => initialProject.task_type === 'image_classification' ? 'hand' : 'draw');
  const [space, setSpace] = useState(false);
  const [visible, setVisible] = useState(true);
  const [zoom, setZoom] = useState(1);
  const [command, setCommand] = useState<ViewCommand>({ action: 'fit', serial: 0 });
  const [polygonCommand, setPolygonCommand] = useState<PolygonCommand>({ action: 'finish', serial: 0 });
  const [draftPointCount, setDraftPointCount] = useState(0);
  const [cancel, setCancel] = useState(0);
  const [modal, setModal] = useState<'negative' | 'help' | 'conflict' | 'recover' | ''>('');
  const [editWarning, setEditWarning] = useState('');
  const [panelOpen] = useState(() => matchMedia('(min-width: 760px)').matches);
  const [aiSuggestions, setAiSuggestions] = useState<AiSuggestion[]>([]);
  const [aiPromptActive, setAiPromptActive] = useState(false);
  const [promptTrigger, setPromptTrigger] = useState<{ point?: [number, number]; serial: number } | null>(null);
  const aiAllowedTasks: AiTaskType[] = isClassification ? ['image_classification'] : ['object_detection', 'polygon_segmentation'];

  function enqueue(operation: () => Promise<void>) {
    writes.current = writes.current.then(operation).catch(() => { if (mounted.current) setStorageWarning(true); });
  }

  useEffect(() => {
    mounted.current = true;
    const lifecycle = new AbortController();
    let mountedHere = true;
    let projectRequest = 0;
    const controller = createSaveQueue({
      revision: initial.revision,
      save: (payload, signal) => write<AssetDetail>(`${assetPath(projectId, assetId)}/annotation-set`, 'PUT', payload,
        AbortSignal.any([signal, AbortSignal.timeout(10000)])),
      onState: (next) => {
        stateRef.current = next;
        setState(next);
        if (next.phase === 'conflict') setModal('conflict');
      },
      onDraft: (content, generation, baseRevision) => {
        const draft = { editId, projectId, assetId, content, generation, baseRevision, updatedAt: Date.now(), version: crypto.randomUUID() };
        latestDraft.current = draft;
        persisted.current = false;
        enqueue(async () => {
          await putDraft(draft);
          if (mountedHere && latestDraft.current?.version === draft.version) { persisted.current = true; setStorageWarning(false); }
        });
      },
      onAcknowledge: (generation) => {
        const adopted = inherited.current;
        const written = latestDraft.current;
        inherited.current = null;
        enqueue(async () => {
          if (written?.generation === generation) await deleteDraftVersion(editId, written.version);
          if (adopted) await deleteDraftVersion(adopted.editId, adopted.version);
        });
        navigation.refresh();
        const requested = ++projectRequest;
        fetch(projectPath(projectId), { signal: lifecycle.signal, cache: 'no-store' }).then(async (result) => {
          if (result.ok) {
            const next = await result.json() as Project;
            if (mountedHere && requested === projectRequest) setProject(next);
          }
        }).catch(() => {});
      },
    });
    queue.current = controller;
    listDrafts(projectId, assetId).then((available) => {
      if (mountedHere && available.length && !stateRef.current.dirty) {
        setDrafts(available.filter((entry) => entry.editId !== editId));
        if (available.some((entry) => entry.editId !== editId)) setModal('recover');
      }
    }).catch(() => { if (mountedHere) setStorageWarning(true); });
    return () => { mountedHere = false; mounted.current = false; lifecycle.abort(); controller.dispose(); queue.current = null; };
  }, [projectId, assetId, editId, initial.revision]);

  useEffect(() => {
    navigationGuard(() => !stateRef.current.dirty || window.confirm(persisted.current ? editor.leaveDraft : editor.leaveUnstored));
    function unload(event: BeforeUnloadEvent) {
      if (stateRef.current.dirty) { event.preventDefault(); event.returnValue = ''; }
    }
    window.addEventListener('beforeunload', unload);
    return () => { navigationGuard(null); window.removeEventListener('beforeunload', unload); };
  }, [navigationGuard, editor]);

  function update(next: AnnotationContent) {
    applyHistory(record(historyRef.current, next));
  }

  function applyHistory(next: typeof history) {
    if (next === historyRef.current) return;
    historyRef.current = next;
    setHistory(next);
    setEditWarning('');
    queue.current?.edit(next.current);
  }

  function restore(snapshot: AnnotationContent) {
    const next = initialHistory(snapshot);
    historyRef.current = next;
    setHistory(next);
    setSelected('');
  }

  function save() { if (!modal) void queue.current?.flush(); }
  function view(action: ViewCommand['action']) { setCommand((previous) => ({ action, serial: previous.serial + 1 })); }
  function polyAction(action: PolygonCommand['action']) { setPolygonCommand((previous) => ({ action, serial: previous.serial + 1 })); }
  function go(id: string | null | undefined) { if (id && id !== assetId) window.location.hash = galleryRoute(projectId, context, id); }

  function edit(box: Annotation) {
    const current = historyRef.current.current;
    const exists = current.annotations.some((item) => item.id === box.id);
    if (!exists && current.annotations.length >= 1000) { setEditWarning(editor.maxBoxes); return; }
    const annotations = exists ? current.annotations.map((item) => item.id === box.id ? box : item) : [...current.annotations, box];
    setSelected(box.id);
    update({ ...current, annotations, status: current.status === 'negative' ? 'pending' : current.status });
  }

  function removeSelected() {
    const current = historyRef.current.current;
    const annotations = current.annotations.filter((box) => box.id !== selected);
    if (annotations.length === current.annotations.length) return;
    setSelected('');
    update({ ...current, annotations, status: !annotations.length && current.status === 'labeled' ? 'pending' : current.status });
  }

  function assignClassification(labelId: string | null) {
    const current = historyRef.current.current;
    if (labelId === null) {
      update({ ...current, annotations: [], classification_label_id: null, status: current.status === 'labeled' ? 'pending' : current.status });
      return;
    }
    update({ ...current, annotations: [], classification_label_id: labelId, status: 'labeled' });
  }

  function negative() {
    setSelected('');
    update({
      ...historyRef.current.current,
      status: 'negative',
      annotations: [],
      ...(isClassification ? { classification_label_id: null } : {}),
    });
    setModal('');
  }

  useEffect(() => {
    function keys(event: KeyboardEvent) {
      if (event.defaultPrevented || event.isComposing || modal || document.querySelector('dialog[open]')) return;
      const target = event.target;
      if (target instanceof Element && target.closest('input, textarea, select, [contenteditable="true"]')) return;
      const key = event.key.toLowerCase();
      if (event.ctrlKey || event.metaKey) {
        if (key === 's') { event.preventDefault(); save(); }
        if (key === 'z' || key === 'y') {
          event.preventDefault();
          applyHistory(key === 'y' || event.shiftKey ? redo(historyRef.current) : undo(historyRef.current));
        }
        return;
      }
      if (event.altKey) return;
      if (key === ' ' && target instanceof Element && target.closest('button, a, summary')) return;
      if (isClassification && /^[1-9]$/.test(key)) {
        const chosen = classes[Number(key) - 1];
        if (chosen) { event.preventDefault(); assignClassification(chosen.id); }
        return;
      }
      const behavior: Record<string, () => void> = isClassification ? {
        ' ': () => setSpace(true),
        escape: () => setCancel((value) => value + 1),
        arrowleft: () => go(navigation.data?.previous_id), arrowright: () => go(navigation.data?.next_id), f: () => view('fit'),
      } : {
        v: () => setTool('select'), b: () => setTool('draw'), p: () => setTool('polygon'), ' ': () => setSpace(true),
        enter: () => { if (tool === 'polygon') polyAction('finish'); },
        backspace: () => { if (tool === 'polygon') polyAction('pop'); },
        escape: () => { setCancel((value) => value + 1); setSelected(''); }, delete: removeSelected,
        arrowleft: () => go(navigation.data?.previous_id), arrowright: () => go(navigation.data?.next_id), f: () => view('fit'),
      };
      if (Object.hasOwn(behavior, key)) {
        if ((key === 'enter' || key === 'backspace') && tool !== 'polygon') return;
        event.preventDefault();
        behavior[key]();
      }
    }
    function release(event: KeyboardEvent) { if (event.code === 'Space') setSpace(false); }
    function blur() { setSpace(false); }
    window.addEventListener('keydown', keys);
    window.addEventListener('keyup', release);
    window.addEventListener('blur', blur);
    return () => { window.removeEventListener('keydown', keys); window.removeEventListener('keyup', release); window.removeEventListener('blur', blur); };
  }, [modal, navigation.data, selected, projectId, assetId, context, tool, isClassification, classes]);

  const current = history.current;
  const selectedBox = current.annotations.find((box) => box.id === selected);
  const labels = new Map(classes.map((label) => [label.id, label]));
  const navigationData = navigation.data;
  const activeFilters = [
    ...[context.status, context.split].filter(Boolean).map((value) => text[value as AnnotationContent['status'] | AnnotationContent['split']]),
    ...(context.label ? [labels.get(context.label)?.name ?? editor.unknownClass] : []),
  ];
  const assignedLabel = current.classification_label_id ? labels.get(current.classification_label_id) : undefined;
  const shortcuts = isClassification
    ? [['1–9', editor.classShortcut], ['Space', editor.keyboardPan], ['Ctrl+Z', editor.undo], ['Ctrl+Shift+Z / Ctrl+Y', editor.redo],
      ['Ctrl+S', editor.manualSave], ['← / →', `${editor.previousImage} / ${editor.nextImage}`], ['F', editor.fit]]
    : [['V', editor.select], ['B', editor.draw], ['P', editor.polygon], ['Enter', editor.finishPolygon],
      ['Backspace', editor.undoVertex], ['Space', editor.keyboardPan], ['Delete', editor.deleteBox],
      ['Esc', editor.cancelGesture], ['Ctrl+Z', editor.undo], ['Ctrl+Shift+Z / Ctrl+Y', editor.redo], ['Ctrl+S', editor.manualSave],
      ['← / →', `${editor.previousImage} / ${editor.nextImage}`], ['F', editor.fit]];

  return <div className="annotation-editor">
    <header className="editor-header">
      <div><a className="back-link" href={galleryRoute(projectId, context)}>← {text.gallery}</a><h1>{project.name}</h1></div>
      <div className="editor-header-tools">
        <span className="editor-progress">{editor.progress(project.completed_count, project.image_count)}</span>
        <span className={`save-state save-${state.phase}`} role="status" data-phase={state.phase}>{editor[state.phase]}</span>
        <button className="primary" type="button" disabled={!state.dirty || state.phase === 'saving' || state.phase === 'conflict'} onClick={save}>{editor.manualSave}</button>
        <button className="editor-help" type="button" aria-label={editor.shortcutHelp} title={editor.shortcutHelp} onClick={() => setModal('help')}>?</button>
      </div>
    </header>
    {storageWarning && <p className="error" role="alert">{editor.draftWarning}</p>}
    {state.phase === 'failed' && <p className="error" role="alert">{errorMessage(text, state.error ?? 'request_failed')}</p>}
    {state.phase === 'conflict' && <div className="request-error"><span>{editor.conflictDescription}</span><button type="button" onClick={() => setModal('conflict')}>{editor.viewConflict}</button></div>}
    {editWarning && <p className="error" role="alert">{editWarning}</p>}
    <div className="editor-grid">
      <aside className="editor-toolbar" aria-label={editor.tools}>
        {!isClassification && <>
          <ToolButton title={editor.select} description={editor.toolHelp.select} icon="↖" pressed={tool === 'select'} onClick={() => setTool('select')} />
          <ToolButton title={editor.draw} description={editor.toolHelp.draw} icon="□" pressed={tool === 'draw'} onClick={() => setTool('draw')} />
          <ToolButton title={editor.polygon} description={editor.toolHelp.polygon} icon="⬠" pressed={tool === 'polygon'} onClick={() => setTool('polygon')} />
        </>}
        <ToolButton title={editor.hand} description={editor.toolHelp.hand} icon="✥" pressed={tool === 'hand' || space} onClick={() => setTool('hand')} />
        <hr />
        <ToolButton title={editor.zoomIn} description={editor.toolHelp.zoomIn} icon="+" onClick={() => view('in')} />
        <ToolButton title={editor.zoomOut} description={editor.toolHelp.zoomOut} icon="−" onClick={() => view('out')} />
        <ToolButton title={editor.fit} description={editor.toolHelp.fit} icon="⤢" onClick={() => view('fit')} />
        <button className="editor-tool actual-size" type="button" aria-label={editor.actual} aria-description={editor.toolHelp.actual} title={editor.toolHelp.actual} onClick={() => view('actual')}>1:1</button>
        <hr />
        <ToolButton title={editor.undo} description={editor.toolHelp.undo} icon="↶" disabled={!history.past.length} onClick={() => applyHistory(undo(historyRef.current))} />
        <ToolButton title={editor.redo} description={editor.toolHelp.redo} icon="↷" disabled={!history.future.length} onClick={() => applyHistory(redo(historyRef.current))} />
      </aside>
      <section className="editor-image-panel" aria-label={initial.original_name}>
        <div className="canvas-top"><strong title={initial.original_name}>{initial.original_name}</strong><span>{initial.width} × {initial.height}</span>
          {isClassification
            ? <span className="boxes-toggle"><span className="editor-badge badge-labeled">{assignedLabel?.name ?? editor.noClassAssigned}</span></span>
            : <label className="boxes-toggle"><input type="checkbox" checked={visible} onChange={(event) => setVisible(event.target.checked)} />{editor.show}</label>}
          <span className="scale" aria-label={editor.viewScale}>{(zoom < .1 ? +(zoom * 100).toFixed(1) : Math.round(zoom * 100))}%</span></div>
        <Viewport asset={initial} src={assetMedia(projectId, assetId)} boxes={isClassification ? [] : current.annotations}
          suggestions={isClassification ? [] : aiSuggestions} classes={classes}
          activeLabel={activeClass} selected={selected} tool={isClassification ? 'hand' : tool} space={space} visible={!isClassification && visible} command={command}
          polygonCommand={polygonCommand} cancel={cancel}
          aiPromptActive={!isClassification && aiPromptActive}
          onAiPromptPoint={(pt) => setPromptTrigger((prev) => ({ point: pt, serial: (prev?.serial ?? 0) + 1 }))}
          onSelect={setSelected} onEdit={edit} onZoom={setZoom} onDraftCount={setDraftPointCount} text={editor} />
        {!isClassification && tool === 'polygon' && <div className="polygon-bar">
          <span>{draftPointCount > 0 ? editor.verticesCount(draftPointCount) : editor.polygonHint}</span>
          {draftPointCount > 0 && <div className="polygon-bar-actions">
            <button type="button" onClick={() => polyAction('pop')}>{editor.undoVertex}</button>
            <button type="button" className="primary" disabled={draftPointCount < 3} onClick={() => polyAction('finish')}>{editor.finishPolygon}</button>
          </div>}
        </div>}
        <div className="canvas-bottom">
          {navigation.error && <RequestError code={navigation.error} text={text} retry={navigation.refresh} />}
          <div className="strip-head">
            <button type="button" aria-label={editor.previousImage} title={editor.previousImage} disabled={!navigationData?.previous_id} onClick={() => go(navigationData?.previous_id)}>←</button>
            <div><strong>{navigationData ? editor.position(navigationData.position, navigationData.total) : text.loading}</strong>
              <small>{activeFilters.length ? activeFilters.join(' · ') : editor.allImages}</small></div>
            <button type="button" aria-label={editor.nextImage} title={editor.nextImage} disabled={!navigationData?.next_id} onClick={() => go(navigationData?.next_id)}>→</button>
          </div>
          {navigationData?.outside_filter && <p className="outside-filter">{editor.outsideFilter}</p>}
          <div className="thumbnail-strip" aria-label={editor.thumbnails}>
            {navigationData?.items.map((item) => <button key={item.id} type="button" onClick={() => go(item.id)} title={item.original_name}
              aria-label={item.original_name} aria-current={item.id === assetId}>
              <img src={assetMedia(projectId, item.id, true)} alt="" loading="lazy" />
            </button>)}
          </div>
        </div>
      </section>
      <details className="editor-inspector" open={panelOpen}>
        <summary>{editor.details}</summary>
        {isClassification ? <section>
          <h2>{editor.assignClass}</h2>
          {!classes.length ? <p className="muted">{editor.addClassFirst}</p> : <>
            <p className="muted">{editor.classificationHint}</p>
            <div className="editor-class-list">{classes.map((label, index) => <button type="button" key={label.id}
              aria-pressed={current.classification_label_id === label.id} onClick={() => assignClassification(label.id)}>
              <span className="label-swatch" style={{ background: labelColor(label.id, label.sort_order) }} />
              <span>{index < 9 ? `${index + 1}. ` : ''}{label.name}</span>
            </button>)}</div>
            {current.classification_label_id && <button className="return-pending" type="button" onClick={() => assignClassification(null)}>{editor.clearClass}</button>}
          </>}
        </section> : <>
        <section>
          <h2>{editor.activeClass}</h2>
          {!classes.length && <p className="muted">{editor.addClassFirst}</p>}
          <div className="editor-class-list">{classes.map((label) => <button type="button" key={label.id}
            aria-pressed={activeClass === label.id} onClick={() => setActiveClass(label.id)}>
            <span className="label-swatch" style={{ background: labelColor(label.id, label.sort_order) }} />{label.name}
          </button>)}</div>
        </section>
        <section>
          <h2>{editor.boxes} <span>{current.annotations.length}</span></h2>
          {!current.annotations.length && <p className="muted">{editor.noBoxes}</p>}
          <div className="editor-box-list">{current.annotations.map((box, index) => <button type="button" key={box.id}
            aria-pressed={selected === box.id} onClick={() => { setSelected(box.id); setTool('select'); }}>
            <span className="label-swatch" style={{ background: labelColor(box.label_id, labels.get(box.label_id)?.sort_order) }} />
            <span>{index + 1}. {labels.get(box.label_id)?.name ?? editor.unknownClass}
              {box.points ? ` (${editor.shapePolygon} · ${box.points.length})` : ''}</span>
          </button>)}</div>
          {selectedBox && <div className="selected-box">
            <h3>{editor.selectedBox} · {selectedBox.points ? `${editor.shapePolygon} (${editor.verticesCount(selectedBox.points.length)})` : editor.shapeBox}</h3>
            {selectedBox.points && <p className="muted">{editor.polygonEditHint}</p>}
            <label className="field">{editor.classForBox}<select value={selectedBox.label_id} onChange={(event) => edit({ ...selectedBox, label_id: event.target.value })}>
              {!labels.has(selectedBox.label_id) && <option value={selectedBox.label_id} disabled>{editor.unknownClass}</option>}
              {classes.map((label) => <option key={label.id} value={label.id}>{label.name}</option>)}
            </select></label>
            <dl className="coordinates" aria-label={editor.coordinates}>
              {([['X', selectedBox.x], ['Y', selectedBox.y], ['W', selectedBox.width], ['H', selectedBox.height]] as const).map(([key, value]) =>
                <div key={key}><dt>{key}</dt><dd>{coordinate(value)}</dd></div>)}
            </dl>
            <button className="danger-text" type="button" onClick={removeSelected}>{editor.deleteBox}</button>
          </div>}
        </section>
        </>}
        <AiAssistPanel
          projectId={projectId}
          targetType="asset"
          targetId={assetId}
          currentRevision={state.revision}
          allowedTasks={aiAllowedTasks}
          classes={classes}
          locale={locale}
          text={text}
          aiPromptActive={aiPromptActive}
          onToggleAiPrompt={isClassification ? undefined : setAiPromptActive}
          promptTrigger={promptTrigger}
          onSuggestionsChange={setAiSuggestions}
          onApproved={(saved, newRevision) => {
            const detail = saved as unknown as AssetDetail;
            restore(contentOf(detail));
            queue.current?.useServer(newRevision);
            navigation.refresh();
          }}
        />
        <section className="asset-completion">
          <h2>{editor.imageState}</h2>
          <span className={`editor-badge badge-${current.status}`}>{text[current.status]}</span>
          <label className="field">{text.split}<select value={current.split} onChange={(event) => update({ ...current, split: event.target.value as AnnotationContent['split'] })}>
            {(['unassigned', 'train', 'val', 'test'] as const).map((split) => <option key={split} value={split}>{text[split]}</option>)}
          </select></label>
          <div className="completion-actions">
            <button className="primary" type="button" disabled={(isClassification ? !current.classification_label_id : !current.annotations.length) || current.status === 'labeled'}
              onClick={() => update({ ...current, status: 'labeled' })}>{editor.finish}</button>
            <button type="button" disabled={current.status === 'negative'} onClick={() => (isClassification ? !!current.classification_label_id : current.annotations.length > 0) ? setModal('negative') : negative()}>{editor.markNegative}</button>
          </div>
          {current.status !== 'pending' && <button className="return-pending" type="button" onClick={() => update({ ...current, status: 'pending' })}>{editor.setPending}</button>}
        </section>
      </details>
    </div>
    {modal === 'negative' && <Dialog title={isClassification ? editor.confirmNegativeClass : editor.confirmNegative} closeText={text.close} close={() => setModal('')}>
      <p>{isClassification ? editor.negativeClassDescription : editor.negativeDescription}</p><div className="actions editor-dialog-actions"><button type="button" onClick={() => setModal('')}>{text.cancel}</button>
        <button className="danger" type="button" onClick={negative}>{editor.markNegative}</button></div>
    </Dialog>}
    {modal === 'help' && <Dialog title={editor.shortcutHelp} closeText={text.close} close={() => setModal('')}>
      <dl className="shortcut-list">{shortcuts.map(([keys, label]) => <div key={keys}><dt><kbd>{keys}</kbd></dt><dd>{label}</dd></div>)}</dl>
    </Dialog>}
    {modal === 'recover' && <Dialog title={editor.recoverHeading} closeText={text.close} close={() => setModal('')}>
      <p>{editor.recoverDescription}</p>
      <ul className="draft-list">{drafts.map((draft) => <li key={draft.editId}>
        <p>{new Intl.DateTimeFormat(locale, { dateStyle: 'short', timeStyle: 'medium' }).format(draft.updatedAt)}<br />
          {editor.revision(draft.baseRevision)} · {editor.boxesCount(draft.content.annotations.length)}</p>
        <div className="actions"><button type="button" onClick={() => {
          enqueue(() => deleteDraftVersion(draft.editId, draft.version));
          setDrafts((items) => items.filter((item) => item.editId !== draft.editId));
        }}>{editor.discard}</button><button className="primary" type="button" onClick={() => {
          inherited.current = draft; restore(draft.content); setModal(''); queue.current?.recover(draft.content, draft.baseRevision);
        }}>{editor.recover}</button></div>
      </li>)}</ul>
      <div className="actions editor-dialog-actions"><button type="button" onClick={() => setModal('')}>{editor.continueSaved}</button></div>
    </Dialog>}
    {modal === 'conflict' && <VersionDialog projectId={projectId} assetId={assetId} current={current} classes={classes}
      close={() => setModal('')} text={text} editor={editor} chooseServer={(server) => {
        restore(contentOf(server)); queue.current?.useServer(server.revision); setModal('');
      }} chooseDraft={(server) => {
        setModal(''); void queue.current?.keepDraft(server.revision);
      }} />}
  </div>;
}

function ToolButton({ title, description, icon, pressed, disabled, onClick }: {
  title: string; description: string; icon: string; pressed?: boolean; disabled?: boolean; onClick: () => void;
}) {
  return <button className="editor-tool" type="button" title={description} aria-label={title} aria-description={description} aria-pressed={pressed} disabled={disabled} onClick={onClick}>
    <span aria-hidden="true">{icon}</span>
  </button>;
}
