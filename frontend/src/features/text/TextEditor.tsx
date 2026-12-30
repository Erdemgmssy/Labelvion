import { useEffect, useMemo, useRef, useState } from 'react';
import type { AiSuggestion, AiTaskType } from '../../api/ai';
import { projectPath, textNavigationPath, textPath, write } from '../../api/workspace';
import type { Label, Project, TextAnnotationContent, TextItemDetail, TextNavigation, TextSpan } from '../../api/workspace';
import { Dialog } from '../../app/Dialog';
import { RequestError } from '../../app/RequestError';
import { useQuery } from '../../app/useQuery';
import { AiAssistPanel } from '../ai/AiAssistPanel';
import { editorMessages } from '../../locales/editor';
import { errorMessage } from '../../locales/messages';
import type { Locale, Messages } from '../../locales/messages';
import { displayLabelName, textMessages } from '../../locales/text';
import { labelColor } from '../editor/colors';
import { initialHistory, record, redo, undo } from '../editor/history';
import { galleryRoute, textRoute } from '../editor/navigation';
import type { GalleryContext } from '../editor/navigation';
import { createSaveQueue } from '../editor/saveQueue';
import type { SaveState } from '../editor/saveQueue';
import { deleteTextDraftVersion, listTextDrafts, putTextDraft } from './textDrafts';
import type { TextDraft } from './textDrafts';
import { TextVersionDialog } from './TextVersionDialog';
import { buildSegments, selectionToCodePointRange, sliceCodePoints } from './unicode';
import './text.css';
import '../editor/editor.css';

interface TextEditorProps {
  projectId: string;
  textId: string;
  context: GalleryContext;
  text: Messages;
  locale: Locale;
  navigationGuard: (check: (() => boolean) | null) => void;
}

export function TextEditor(props: TextEditorProps) {
  const item = useQuery<TextItemDetail>(textPath(props.projectId, props.textId));
  const project = useQuery<Project>(projectPath(props.projectId));
  const labels = useQuery<Label[]>(`${projectPath(props.projectId)}/labels`);
  const error = item.error || project.error || labels.error;
  if (error) {
    return <RequestError code={error} text={props.text} retry={() => { item.refresh(); project.refresh(); labels.refresh(); }} />;
  }
  if (!item.data || !project.data || !labels.data) return <p role="status">{props.text.loading}</p>;
  return <TextEditorSession {...props} initial={item.data} initialProject={project.data} classes={labels.data} />;
}

function contentOf(detail: TextItemDetail): TextAnnotationContent {
  return {
    classification_label_id: detail.classification_label_id ?? null,
    spans: detail.spans ?? [],
    status: detail.status,
    split: detail.split,
  };
}

function TextEditorSession({ projectId, textId, context, text, locale, navigationGuard, initial, initialProject, classes }: TextEditorProps & {
  initial: TextItemDetail; initialProject: Project; classes: Label[];
}) {
  const editor = editorMessages[locale];
  const t = textMessages[locale];
  const isSpanTask = initialProject.task_type === 'span_annotation';
  const navigation = useQuery<TextNavigation>(textNavigationPath(projectId, textId, context.status, context.split, context.label ?? ''));
  const [project, setProject] = useState(initialProject);
  const [history, setHistory] = useState(() => initialHistory<TextAnnotationContent>(contentOf(initial)));
  const historyRef = useRef(history);
  const [state, setState] = useState<SaveState>({ revision: initial.revision, phase: 'unchanged', dirty: false });
  const stateRef = useRef(state);
  const queue = useRef<ReturnType<typeof createSaveQueue<TextAnnotationContent>> | null>(null);
  const [editId] = useState(() => crypto.randomUUID());
  const inherited = useRef<TextDraft | null>(null);
  const latestDraft = useRef<TextDraft | null>(null);
  const writes = useRef(Promise.resolve());
  const persisted = useRef(false);
  const mounted = useRef(false);
  const docRef = useRef<HTMLElement>(null);
  const [drafts, setDrafts] = useState<TextDraft[]>([]);
  const [storageWarning, setStorageWarning] = useState(false);
  const [activeClass, setActiveClass] = useState(classes[0]?.id ?? '');
  const [selectedSpanId, setSelectedSpanId] = useState('');
  const [spanWarning, setSpanWarning] = useState('');
  const [modal, setModal] = useState<'negative' | 'help' | 'conflict' | 'recover' | ''>('');
  const [panelOpen] = useState(() => matchMedia('(min-width: 760px)').matches);
  const [aiSuggestions, setAiSuggestions] = useState<AiSuggestion[]>([]);
  const aiAllowedTasks: AiTaskType[] = isSpanTask
    ? ['span_annotation']
    : project.template === 'sentiment_analysis'
      ? ['sentiment_analysis', 'text_classification']
      : ['text_classification'];

  function enqueue(operation: () => Promise<void>) {
    writes.current = writes.current.then(operation).catch(() => { if (mounted.current) setStorageWarning(true); });
  }

  useEffect(() => {
    mounted.current = true;
    const lifecycle = new AbortController();
    let mountedHere = true;
    let projectRequest = 0;
    const controller = createSaveQueue<TextAnnotationContent>({
      revision: initial.revision,
      save: (payload, signal) => write<TextItemDetail>(`${textPath(projectId, textId)}/annotation-set`, 'PUT', payload,
        AbortSignal.any([signal, AbortSignal.timeout(10000)])),
      onState: (next) => {
        stateRef.current = next;
        setState(next);
        if (next.phase === 'conflict') setModal('conflict');
      },
      onDraft: (content, generation, baseRevision) => {
        const draft: TextDraft = { editId, projectId, textId, content, generation, baseRevision, updatedAt: Date.now(), version: crypto.randomUUID() };
        latestDraft.current = draft;
        persisted.current = false;
        enqueue(async () => {
          await putTextDraft(draft);
          if (mountedHere && latestDraft.current?.version === draft.version) { persisted.current = true; setStorageWarning(false); }
        });
      },
      onAcknowledge: (generation) => {
        const adopted = inherited.current;
        const written = latestDraft.current;
        inherited.current = null;
        enqueue(async () => {
          if (written?.generation === generation) await deleteTextDraftVersion(editId, written.version);
          if (adopted) await deleteTextDraftVersion(adopted.editId, adopted.version);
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
    listTextDrafts(projectId, textId).then((available) => {
      if (mountedHere && available.length && !stateRef.current.dirty) {
        setDrafts(available.filter((entry) => entry.editId !== editId));
        if (available.some((entry) => entry.editId !== editId)) setModal('recover');
      }
    }).catch(() => { if (mountedHere) setStorageWarning(true); });
    return () => { mountedHere = false; mounted.current = false; lifecycle.abort(); controller.dispose(); queue.current = null; };
  }, [projectId, textId, editId, initial.revision]);

  useEffect(() => {
    navigationGuard(() => !stateRef.current.dirty || window.confirm(persisted.current ? editor.leaveDraft : editor.leaveUnstored));
    function unload(event: BeforeUnloadEvent) {
      if (stateRef.current.dirty) { event.preventDefault(); event.returnValue = ''; }
    }
    window.addEventListener('beforeunload', unload);
    return () => { navigationGuard(null); window.removeEventListener('beforeunload', unload); };
  }, [navigationGuard, editor]);

  function update(next: TextAnnotationContent) {
    applyHistory(record(historyRef.current, next));
  }

  function applyHistory(next: typeof history) {
    if (next === historyRef.current) return;
    historyRef.current = next;
    setHistory(next);
    setSpanWarning('');
    queue.current?.edit(next.current);
  }

  function restore(snapshot: TextAnnotationContent) {
    const next = initialHistory<TextAnnotationContent>(snapshot);
    historyRef.current = next;
    setHistory(next);
    setSelectedSpanId('');
  }

  function save() { if (!modal) void queue.current?.flush(); }
  function go(id: string | null | undefined) { if (id && id !== textId) window.location.hash = textRoute(projectId, context, id); }

  function assignClass(labelId: string | null) {
    const current = historyRef.current.current;
    if (labelId === null) {
      update({ ...current, classification_label_id: null, spans: [], status: current.status === 'labeled' ? 'pending' : current.status });
      return;
    }
    update({ ...current, classification_label_id: labelId, spans: [], status: 'labeled' });
  }

  function upsertSpan(span: TextSpan) {
    const current = historyRef.current.current;
    const exists = current.spans.some((item) => item.id === span.id);
    if (!exists && current.spans.length >= 1000) { setSpanWarning(editor.maxBoxes); return; }
    const duplicate = current.spans.some((item) => item.id !== span.id && item.label_id === span.label_id && item.start === span.start && item.end === span.end);
    if (duplicate) return;
    const spans = (exists ? current.spans.map((item) => item.id === span.id ? span : item) : [...current.spans, span])
      .sort((a, b) => a.start - b.start || a.end - b.end);
    setSelectedSpanId(span.id);
    update({ ...current, classification_label_id: null, spans, status: current.status === 'negative' ? 'pending' : current.status });
  }

  function removeSpan(id: string) {
    const current = historyRef.current.current;
    const spans = current.spans.filter((item) => item.id !== id);
    if (spans.length === current.spans.length) return;
    if (selectedSpanId === id) setSelectedSpanId('');
    update({ ...current, spans, status: !spans.length && current.status === 'labeled' ? 'pending' : current.status });
  }

  function handleSelectionEnd() {
    if (!isSpanTask || !activeClass || !docRef.current) return;
    const selection = window.getSelection();
    const range = selectionToCodePointRange(docRef.current, selection);
    if (!range) return;
    let [start, end] = range;
    const rawSlice = sliceCodePoints(initial.content, start, end);
    if (!rawSlice.trim()) {
      setSpanWarning(t.selectionEmpty);
      selection?.removeAllRanges();
      return;
    }
    // Trim accidental leading/trailing spaces while preserving exact interior characters.
    const leading = rawSlice.length - rawSlice.trimStart().length;
    const trailing = rawSlice.length - rawSlice.trimEnd().length;
    start += leading;
    end -= trailing;
    selection?.removeAllRanges();
    if (end > start) {
      upsertSpan({ id: crypto.randomUUID(), label_id: activeClass, start, end });
    }
  }

  function negative() {
    setSelectedSpanId('');
    update({ ...historyRef.current.current, classification_label_id: null, spans: [], status: 'negative' });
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
      if (/^[1-9]$/.test(key)) {
        const chosen = classes[Number(key) - 1];
        if (chosen) {
          event.preventDefault();
          if (isSpanTask) setActiveClass(chosen.id);
          else assignClass(chosen.id);
        }
        return;
      }
      if (isSpanTask && (key === 'delete' || key === 'backspace') && selectedSpanId) {
        event.preventDefault();
        removeSpan(selectedSpanId);
        return;
      }
      if (key === 'escape') { setSelectedSpanId(''); return; }
      if (key === 'arrowleft') { event.preventDefault(); go(navigation.data?.previous_id); }
      if (key === 'arrowright') { event.preventDefault(); go(navigation.data?.next_id); }
    }
    window.addEventListener('keydown', keys);
    return () => window.removeEventListener('keydown', keys);
  }, [modal, navigation.data, projectId, textId, context, isSpanTask, classes, selectedSpanId]);

  const current = history.current;
  const labels = useMemo(() => new Map(classes.map((label) => [label.id, label])), [classes]);
  const segments = useMemo(() => (isSpanTask ? buildSegments(initial.content, current.spans) : []), [isSpanTask, initial.content, current.spans]);
  const assignedLabel = current.classification_label_id ? labels.get(current.classification_label_id) : undefined;
  const selectedSpan = current.spans.find((span) => span.id === selectedSpanId);
  const navigationData = navigation.data;
  const activeFilters = [
    ...[context.status, context.split].filter(Boolean).map((value) => text[value as TextAnnotationContent['status'] | TextAnnotationContent['split']]),
    ...(context.label ? [labels.has(context.label) ? displayLabelName(labels.get(context.label)!.name, locale, project.template) : editor.unknownClass] : []),
  ];
  const shortcuts = [
    ['1–9', isSpanTask ? t.activeSpanLabel : t.classShortcut],
    ...(isSpanTask ? [['Delete', t.deleteSpan]] : []),
    ['Ctrl+Z', editor.undo],
    ['Ctrl+Shift+Z / Ctrl+Y', editor.redo],
    ['Ctrl+S', editor.manualSave],
    ['← / →', `${t.previousText} / ${t.nextText}`],
  ];

  const canFinish = isSpanTask ? current.spans.length > 0 : !!current.classification_label_id;
  const hasAnnotations = isSpanTask ? current.spans.length > 0 : !!current.classification_label_id;

  return <div className="annotation-editor">
    <header className="editor-header">
      <div><a className="back-link" href={galleryRoute(projectId, context)}>← {t.backToTexts}</a><h1>{project.name}</h1></div>
      <div className="editor-header-tools">
        <span className="editor-progress">{editor.progress(project.completed_count, project.image_count)}</span>
        <span className={`save-state save-${state.phase}`} role="status" data-phase={state.phase}>{editor[state.phase]}</span>
        <button type="button" disabled={!history.past.length} aria-label={editor.undo} title={editor.toolHelp.undo} onClick={() => applyHistory(undo(historyRef.current))}>↶</button>
        <button type="button" disabled={!history.future.length} aria-label={editor.redo} title={editor.toolHelp.redo} onClick={() => applyHistory(redo(historyRef.current))}>↷</button>
        <button className="primary" type="button" disabled={!state.dirty || state.phase === 'saving' || state.phase === 'conflict'} onClick={save}>{editor.manualSave}</button>
        <button className="editor-help" type="button" aria-label={editor.shortcutHelp} title={editor.shortcutHelp} onClick={() => setModal('help')}>?</button>
      </div>
    </header>
    {storageWarning && <p className="error" role="alert">{editor.draftWarning}</p>}
    {state.phase === 'failed' && <p className="error" role="alert">{errorMessage(text, state.error ?? 'request_failed')}</p>}
    {spanWarning && <p className="error" role="alert">{spanWarning}</p>}
    {state.phase === 'conflict' && <div className="request-error"><span>{editor.conflictDescription}</span><button type="button" onClick={() => setModal('conflict')}>{editor.viewConflict}</button></div>}

    <div className="text-editor-grid">
      <section className="text-document-panel" aria-label={initial.original_name}>
        <div className="text-document-top">
          <strong>{initial.original_name}{initial.source_row ? ` #${initial.source_row}` : ''}</strong>
          <div style={{ display: 'flex', alignItems: 'center', gap: '.6rem' }}>
            <span className="muted">{t.characters(initial.char_count)}</span>
            {isSpanTask
              ? <span className="editor-badge badge-labeled">{t.spansCount(current.spans.length)}</span>
              : <span className={`editor-badge ${assignedLabel ? 'badge-labeled' : ''}`}>
                  {assignedLabel ? displayLabelName(assignedLabel.name, locale, project.template) : t.noClassAssigned}
                </span>}
          </div>
        </div>
        {isSpanTask ? (
          <article ref={docRef} className="text-document-body" onMouseUp={handleSelectionEnd} onKeyUp={handleSelectionEnd}>
            {segments.map((seg) => {
              const hasAiOverlap = aiSuggestions.some((s) => {
                const st = typeof s.payload.start === 'number' ? s.payload.start : -1;
                const en = typeof s.payload.end === 'number' ? s.payload.end : -1;
                return st < seg.end && en > seg.start;
              });
              if (!seg.spans.length) {
                return <span key={`${seg.start}-${seg.end}`} className={hasAiOverlap ? 'text-span-suggested' : undefined}
                  data-cp-start={seg.start} data-cp-end={seg.end}>{seg.text}</span>;
              }
              const topSpan = seg.spans.find((s) => s.id === selectedSpanId) ?? seg.spans[seg.spans.length - 1];
              const topLabel = labels.get(topSpan.label_id);
              const color = labelColor(topSpan.label_id, topLabel?.sort_order);
              const isSelected = seg.spans.some((s) => s.id === selectedSpanId);
              return (
                <span key={`${seg.start}-${seg.end}`} className={`text-span-mark${isSelected ? ' is-selected' : ''}`}
                  style={{ backgroundColor: `${color}2b`, borderBottomColor: color }}
                  onClick={() => { if (!window.getSelection()?.toString()) setSelectedSpanId(topSpan.id); }}>
                  <span data-cp-start={seg.start} data-cp-end={seg.end}>{seg.text}</span>
                  {seg.endingSpans.map((endSpan) => {
                    const lbl = labels.get(endSpan.label_id);
                    const tagColor = labelColor(endSpan.label_id, lbl?.sort_order);
                    return <span key={endSpan.id} className="text-span-tag" data-non-text="true"
                      style={{ backgroundColor: tagColor, color: '#fff', userSelect: 'none' }}
                      onClick={(event) => { event.stopPropagation(); setSelectedSpanId(endSpan.id); }}>
                      {lbl ? displayLabelName(lbl.name, locale, project.template) : editor.unknownClass}
                    </span>;
                  })}
                </span>
              );
            })}
          </article>
        ) : (
          <article className="text-document-body">{initial.content}</article>
        )}
        <div className="text-document-bottom">
          {isSpanTask && <p className="muted" style={{ fontSize: '.78rem' }}>{t.overlapHint}</p>}
          {navigation.error && <RequestError code={navigation.error} text={text} retry={navigation.refresh} />}
          <div className="text-nav-strip">
            <button type="button" aria-label={t.previousText} title={t.previousText} disabled={!navigationData?.previous_id} onClick={() => go(navigationData?.previous_id)}>← {text.previous}</button>
            <div style={{ textAlign: 'center' }}>
              <strong>{navigationData ? t.position(navigationData.position, navigationData.total) : text.loading}</strong>
              <small>{activeFilters.length ? activeFilters.join(' · ') : t.allTexts}</small>
            </div>
            <button type="button" aria-label={t.nextText} title={t.nextText} disabled={!navigationData?.next_id} onClick={() => go(navigationData?.next_id)}>{text.next} →</button>
          </div>
          {navigationData?.outside_filter && <p className="outside-filter" style={{ color: 'var(--sev-warning-fg)' }}>{editor.outsideFilter}</p>}
          {navigationData && navigationData.items.length > 1 && <div className="text-nav-pills">
            {navigationData.items.map((navItem) => <button key={navItem.id} type="button" aria-current={navItem.id === textId}
              onClick={() => go(navItem.id)} title={navItem.preview}>
              {navItem.original_name}{navItem.source_row ? ` #${navItem.source_row}` : ''}
            </button>)}
          </div>}
        </div>
      </section>

      <details className="editor-inspector" open={panelOpen}>
        <summary>{editor.details}</summary>
        {isSpanTask ? <>
          <section>
            <h2>{t.activeSpanLabel}</h2>
            {!classes.length ? <p className="muted">{editor.addClassFirst}</p> : <>
              <p className="muted">{t.spanSelectionHint}</p>
              <div className="editor-class-list">{classes.map((label, index) => <button type="button" key={label.id}
                aria-pressed={activeClass === label.id} onClick={() => setActiveClass(label.id)}>
                <span className="label-swatch" style={{ background: labelColor(label.id, label.sort_order) }} />
                <span>{index < 9 ? `${index + 1}. ` : ''}{label.name}</span>
              </button>)}</div>
            </>}
          </section>
          <section>
            <h2>{t.spansHeading} <span>{current.spans.length}</span></h2>
            {!current.spans.length && <p className="muted">{t.noSpans}</p>}
            <div className="editor-box-list">{current.spans.map((span, index) => {
              const lbl = labels.get(span.label_id);
              const quote = sliceCodePoints(initial.content, span.start, span.end);
              return <button type="button" key={span.id} aria-pressed={selectedSpanId === span.id} onClick={() => setSelectedSpanId(span.id)}>
                <span className="label-swatch" style={{ background: labelColor(span.label_id, lbl?.sort_order) }} />
                <span>{index + 1}. {lbl?.name ?? editor.unknownClass} — “{quote.length > 26 ? `${quote.slice(0, 26)}…` : quote}”</span>
              </button>;
            })}</div>
            {selectedSpan && <div className="selected-box">
              <h3>{t.selectedSpan}</h3>
              <p className="span-quote">{sliceCodePoints(initial.content, selectedSpan.start, selectedSpan.end)}</p>
              <label className="field">{t.classForSpan}<select value={selectedSpan.label_id}
                onChange={(event) => upsertSpan({ ...selectedSpan, label_id: event.target.value })}>
                {!labels.has(selectedSpan.label_id) && <option value={selectedSpan.label_id} disabled>{editor.unknownClass}</option>}
                {classes.map((label) => <option key={label.id} value={label.id}>{label.name}</option>)}
              </select></label>
              <div className="coordinates" style={{ gridTemplateColumns: 'repeat(2, minmax(0, 1fr))' }}>
                <div><dt>{t.spanStart}</dt><dd><input type="number" min={0} max={selectedSpan.end - 1} value={selectedSpan.start}
                  style={{ width: '100%', minHeight: '1.8rem', padding: '.15rem .3rem' }}
                  onChange={(event) => {
                    const nextStart = Number(event.target.value);
                    if (Number.isInteger(nextStart) && nextStart >= 0 && nextStart < selectedSpan.end) {
                      upsertSpan({ ...selectedSpan, start: nextStart });
                    }
                  }} /></dd></div>
                <div><dt>{t.spanEnd}</dt><dd><input type="number" min={selectedSpan.start + 1} max={initial.char_count} value={selectedSpan.end}
                  style={{ width: '100%', minHeight: '1.8rem', padding: '.15rem .3rem' }}
                  onChange={(event) => {
                    const nextEnd = Number(event.target.value);
                    if (Number.isInteger(nextEnd) && nextEnd > selectedSpan.start && nextEnd <= initial.char_count) {
                      upsertSpan({ ...selectedSpan, end: nextEnd });
                    }
                  }} /></dd></div>
              </div>
              <button className="danger-text" type="button" onClick={() => removeSpan(selectedSpan.id)}>{t.deleteSpan}</button>
            </div>}
          </section>
        </> : (
          <section>
            <h2>{t.assignClass}</h2>
            {!classes.length ? <p className="muted">{editor.addClassFirst}</p> : <>
              <p className="muted">{t.classificationHint}</p>
              <div className="editor-class-list">{classes.map((label, index) => <button type="button" key={label.id}
                aria-pressed={current.classification_label_id === label.id} onClick={() => assignClass(label.id)}>
                <span className="label-swatch" style={{ background: labelColor(label.id, label.sort_order) }} />
                <span>{index < 9 ? `${index + 1}. ` : ''}{displayLabelName(label.name, locale, project.template)}</span>
              </button>)}</div>
              {current.classification_label_id && <button className="return-pending" type="button" onClick={() => assignClass(null)}>{t.clearClass}</button>}
            </>}
          </section>
        )}
        <AiAssistPanel
          projectId={projectId}
          targetType="text"
          targetId={textId}
          currentRevision={state.revision}
          allowedTasks={aiAllowedTasks}
          classes={classes}
          locale={locale}
          text={text}
          onSuggestionsChange={setAiSuggestions}
          onApproved={(saved, newRevision) => {
            const detail = saved as unknown as TextItemDetail;
            restore(contentOf(detail));
            queue.current?.useServer(newRevision);
            navigation.refresh();
          }}
        />
        <section className="asset-completion">
          <h2>{editor.imageState}</h2>
          <span className={`editor-badge badge-${current.status}`}>{text[current.status]}</span>
          <label className="field">{text.split}<select value={current.split} onChange={(event) => update({ ...current, split: event.target.value as TextAnnotationContent['split'] })}>
            {(['unassigned', 'train', 'val', 'test'] as const).map((split) => <option key={split} value={split}>{text[split]}</option>)}
          </select></label>
          <div className="completion-actions">
            <button className="primary" type="button" disabled={!canFinish || current.status === 'labeled'}
              onClick={() => update({ ...current, status: 'labeled' })}>{editor.finish}</button>
            <button type="button" disabled={current.status === 'negative'} onClick={() => hasAnnotations ? setModal('negative') : negative()}>{editor.markNegative}</button>
          </div>
          {current.status !== 'pending' && <button className="return-pending" type="button" onClick={() => update({ ...current, status: 'pending' })}>{editor.setPending}</button>}
        </section>
      </details>
    </div>

    {modal === 'negative' && <Dialog title={t.confirmNegativeText} closeText={text.close} close={() => setModal('')}>
      <p>{t.negativeTextDescription}</p><div className="actions editor-dialog-actions"><button type="button" onClick={() => setModal('')}>{text.cancel}</button>
        <button className="danger" type="button" onClick={negative}>{editor.markNegative}</button></div>
    </Dialog>}
    {modal === 'help' && <Dialog title={editor.shortcutHelp} closeText={text.close} close={() => setModal('')}>
      <dl className="shortcut-list">{shortcuts.map(([keys, label]) => <div key={keys}><dt><kbd>{keys}</kbd></dt><dd>{label}</dd></div>)}</dl>
    </Dialog>}
    {modal === 'recover' && <Dialog title={editor.recoverHeading} closeText={text.close} close={() => setModal('')}>
      <p>{editor.recoverDescription}</p>
      <ul className="draft-list">{drafts.map((draft) => <li key={draft.editId}>
        <p>{new Intl.DateTimeFormat(locale, { dateStyle: 'short', timeStyle: 'medium' }).format(draft.updatedAt)}<br />
          {editor.revision(draft.baseRevision)}{isSpanTask ? ` · ${t.spansCount(draft.content.spans.length)}` : ''}</p>
        <div className="actions"><button type="button" onClick={() => {
          enqueue(() => deleteTextDraftVersion(draft.editId, draft.version));
          setDrafts((items) => items.filter((item) => item.editId !== draft.editId));
        }}>{editor.discard}</button><button className="primary" type="button" onClick={() => {
          inherited.current = draft; restore(draft.content); setModal(''); queue.current?.recover(draft.content, draft.baseRevision);
        }}>{editor.recover}</button></div>
      </li>)}</ul>
      <div className="actions editor-dialog-actions"><button type="button" onClick={() => setModal('')}>{editor.continueSaved}</button></div>
    </Dialog>}
    {modal === 'conflict' && <TextVersionDialog project={project} textId={textId} current={current} classes={classes}
      close={() => setModal('')} text={text} editor={editor} locale={locale} chooseServer={(server) => {
        restore(contentOf(server)); queue.current?.useServer(server.revision); setModal('');
      }} chooseDraft={(server) => {
        setModal(''); void queue.current?.keepDraft(server.revision);
      }} />}
  </div>;
}
