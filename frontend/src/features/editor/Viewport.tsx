import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { PointerEvent as ReactPointerEvent } from 'react';
import type { Annotation, Asset, Label } from '../../api/workspace';
import type { EditorMessages } from '../../locales/editor';
import { labelColor } from './colors';
import { centered, clamp, drawBox, fitted, inside, moveBox, pan, rectClamped, resizeBox, toImage, zoomAt } from './geometry';
import type { Handle, Point, Rect, Size, View } from './geometry';

export type Tool = 'select' | 'draw' | 'hand';
export type ViewCommand = { action: 'fit' | 'actual' | 'in' | 'out'; serial: number };
type Gesture = { pointer: number; start: Point } & (
  { type: 'pan'; view: View } | { type: 'draw'; label: string } | { type: 'move'; box: Annotation }
  | { type: 'resize'; box: Annotation; grip: Handle }
);

const handles: [Handle, number, number][] = [
  ['nw', 0, 0], ['n', .5, 0], ['ne', 1, 0], ['e', 1, .5],
  ['se', 1, 1], ['s', .5, 1], ['sw', 0, 1], ['w', 0, .5],
];

function clientToSvg(svg: SVGSVGElement, x: number, y: number): Point | null {
  const matrix = svg.getScreenCTM();
  if (!matrix) return null;
  const point = new DOMPoint(x, y).matrixTransform(matrix.inverse());
  return Number.isFinite(point.x) && Number.isFinite(point.y) ? point : null;
}

function boxForGesture(gesture: Exclude<Gesture, { type: 'pan' }>, point: Point, bounds: Size): Annotation {
  const delta = { x: point.x - gesture.start.x, y: point.y - gesture.start.y };
  if (gesture.type === 'draw') return { ...drawBox(gesture.start, point, bounds), id: '', label_id: gesture.label };
  const rect = gesture.type === 'move' ? moveBox(gesture.box, delta, bounds) : resizeBox(gesture.box, delta, gesture.grip, bounds);
  return { ...gesture.box, ...rect };
}

export function Viewport({ asset, src, boxes, classes, activeLabel, selected, tool, space, visible, command, cancel,
  onSelect, onEdit, onZoom, text }: {
  asset: Asset; src: string; boxes: Annotation[]; classes: Label[]; activeLabel: string;
  selected: string; tool: Tool; space: boolean; visible: boolean; command: ViewCommand; cancel: number;
  onSelect: (id: string) => void; onEdit: (box: Annotation) => void; onZoom: (scale: number) => void; text: EditorMessages;
}) {
  const root = useRef<SVGSVGElement>(null);
  const gesture = useRef<Gesture | null>(null);
  const fitting = useRef(true);
  const dimensions = useRef<Size>({ width: 1, height: 1 });
  const viewRef = useRef<View>({ x: 0, y: 0, scale: 1 });
  const [viewport, setViewport] = useState<Size>(dimensions.current);
  const [view, setView] = useState<View>(viewRef.current);
  const [preview, setPreview] = useState<Annotation | null>(null);
  const [loading, setLoading] = useState<'loading' | 'ready' | 'missing' | 'dimensions'>('loading');
  const bounds = { width: asset.width, height: asset.height };
  const ready = loading === 'ready' && viewport.width > 1 && viewport.height > 1;

  function applyView(value: View) {
    viewRef.current = value;
    setView(value);
    onZoom(value.scale);
  }

  function zoom(point: Point, factor: number) {
    const current = viewRef.current;
    const fit = fitted(dimensions.current, bounds).scale;
    const scale = clamp(current.scale * factor, Math.max(.00001, fit / 5), Math.max(24, fit * 2));
    fitting.current = false;
    applyView(zoomAt(current, point, scale));
  }

  useLayoutEffect(() => {
    const svg = root.current!;
    function measure(width: number, height: number) {
      if (width <= 0 || height <= 0) return;
      dimensions.current = { width, height };
      setViewport(dimensions.current);
      if (fitting.current) applyView(fitted(dimensions.current, bounds));
    }
    measure(svg.clientWidth, svg.clientHeight);
    const observer = new ResizeObserver(([entry]) => measure(entry.contentRect.width, entry.contentRect.height));
    observer.observe(svg);
    return () => observer.disconnect();
  }, [asset.width, asset.height]);

  useEffect(() => {
    const image = new Image();
    image.onload = () => setLoading(image.naturalWidth === asset.width && image.naturalHeight === asset.height ? 'ready' : 'dimensions');
    image.onerror = () => setLoading('missing');
    image.src = src;
    return () => { image.onload = null; image.onerror = null; };
  }, [asset.width, asset.height, src]);

  useEffect(() => {
    if (command.serial === 0) return;
    const currentSize = dimensions.current;
    const middle = { x: currentSize.width / 2, y: currentSize.height / 2 };
    if (command.action === 'fit' || command.action === 'actual') {
      fitting.current = command.action === 'fit';
      applyView(fitting.current ? fitted(currentSize, bounds) : centered(currentSize, bounds, 1));
    } else {
      zoom(middle, command.action === 'in' ? 1.25 : .8);
    }
  }, [command]);

  useEffect(() => {
    const svg = root.current!;
    function wheel(event: WheelEvent) {
      if (!ready || gesture.current) return;
      event.preventDefault();
      const point = clientToSvg(svg, event.clientX, event.clientY);
      if (!point) return;
      const amount = event.deltaY * (event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? dimensions.current.height : 1);
      zoom(point, Math.exp(clamp(-amount * .0015, -.7, .7)));
    }
    svg.addEventListener('wheel', wheel, { passive: false });
    return () => svg.removeEventListener('wheel', wheel);
  }, [ready, asset.width, asset.height]);

  function cancelPointer() {
    const previous = gesture.current;
    gesture.current = null;
    setPreview(null);
    if (previous && root.current?.hasPointerCapture(previous.pointer)) root.current.releasePointerCapture(previous.pointer);
  }

  useEffect(() => { cancelPointer(); }, [cancel, tool]);

  function start(event: ReactPointerEvent<SVGSVGElement>) {
    if (!ready || !event.isPrimary || event.button !== 0 || gesture.current) return;
    const screen = clientToSvg(event.currentTarget, event.clientX, event.clientY);
    if (!screen) return;
    const point = toImage(screen, viewRef.current);
    const target = (event.target as Element).closest<SVGElement>('[data-box]');
    const box = boxes.find((item) => item.id === target?.dataset.box);
    const grip = target?.dataset.handle as Handle | undefined;
    if (tool === 'hand' || space) {
      fitting.current = false;
      gesture.current = { type: 'pan', pointer: event.pointerId, start: screen, view: viewRef.current };
    } else if (tool === 'draw' && activeLabel && inside(point, bounds)) {
      gesture.current = { type: 'draw', pointer: event.pointerId, start: point, label: activeLabel };
    } else if (tool === 'select' && box) {
      onSelect(box.id);
      gesture.current = grip
        ? { type: 'resize', pointer: event.pointerId, start: point, box, grip }
        : { type: 'move', pointer: event.pointerId, start: point, box };
    } else if (tool === 'select') {
      onSelect('');
    }
    if (gesture.current) {
      event.preventDefault();
      event.currentTarget.focus({ preventScroll: true });
      event.currentTarget.setPointerCapture(event.pointerId);
    }
  }

  function motion(event: ReactPointerEvent<SVGSVGElement>, finish: boolean) {
    const active = gesture.current;
    if (!active || active.pointer !== event.pointerId) return;
    const screen = clientToSvg(event.currentTarget, event.clientX, event.clientY);
    if (!screen) { if (finish) cancelPointer(); return; }
    if (active.type === 'pan') {
      applyView(pan(active.view, { x: screen.x - active.start.x, y: screen.y - active.start.y }));
    } else {
      const candidate = boxForGesture(active, toImage(screen, viewRef.current), bounds);
      if (!finish) {
        setPreview(candidate);
      } else {
        const box = { ...candidate, ...rectClamped(candidate, bounds) };
        if (active.type === 'draw') {
          if (box.width >= 1 && box.height >= 1) onEdit({ ...box, id: crypto.randomUUID() });
        } else if (changed(box, active.box)) {
          onEdit(box);
        }
      }
    }
    if (finish) cancelPointer();
  }

  const labels = new Map(classes.map((label) => [label.id, label]));
  const renderBoxes = visible ? boxes.filter((box) => box.id !== preview?.id) : [];
  if (preview) renderBoxes.push(preview);
  const gripSize = 9 / view.scale;
  const fontSize = 12 / view.scale;

  return (
    <div className="editor-canvas" data-tool={space ? 'hand' : tool}>
      <svg ref={root} aria-label={text.canvas} role="group" tabIndex={0}
        viewBox={`0 0 ${viewport.width} ${viewport.height}`} preserveAspectRatio="none"
        onPointerDown={start} onPointerMove={(event) => motion(event, false)} onPointerUp={(event) => motion(event, true)}
        onPointerCancel={cancelPointer} onLostPointerCapture={cancelPointer}>
        {ready && <g transform={`translate(${view.x} ${view.y}) scale(${view.scale})`}>
          <image href={src} width={bounds.width} height={bounds.height} preserveAspectRatio="none" />
          {renderBoxes.map((box) => {
            const label = labels.get(box.label_id);
            const color = labelColor(box.label_id, label?.sort_order);
            const active = box.id === selected && !!box.id;
            return <g key={box.id || 'preview'}>
              <rect x={box.x} y={box.y} width={box.width} height={box.height} fill="none" stroke="#101814"
                strokeOpacity=".92" strokeWidth={active ? 5.5 : 4} vectorEffect="non-scaling-stroke" pointerEvents="none" />
              <rect className="annotation-box" data-box={box.id} x={box.x} y={box.y} width={box.width} height={box.height}
                fill={color} fillOpacity={active ? .14 : .06} stroke={color} strokeWidth={active ? 2.8 : 2} vectorEffect="non-scaling-stroke" />
              <text x={box.x + 3 / view.scale} y={box.y > fontSize * 1.4 ? box.y - 4 / view.scale : box.y + fontSize * 1.2}
                fill={color} stroke="#151d1a" strokeWidth={3 / view.scale} paintOrder="stroke" strokeLinejoin="round"
                pointerEvents="none" fontSize={fontSize}>{label?.name ?? text.unknownClass}</text>
              {active && tool === 'select' && handles.map(([handle, x, y]) => <rect className={`box-grip grip-${handle}`} key={handle}
                data-box={box.id} data-handle={handle} x={box.x + x * box.width - gripSize / 2} y={box.y + y * box.height - gripSize / 2}
                width={gripSize} height={gripSize} fill={color} stroke="#142a24" strokeWidth="1" vectorEffect="non-scaling-stroke" />)}
            </g>;
          })}
        </g>}
      </svg>
      {!ready && <p className="canvas-message" role="status">
        {loading === 'missing' ? text.missingImage : loading === 'dimensions' ? text.invalidDimensions : text.loadingImage}
      </p>}
    </div>
  );
}

function changed(a: Rect, b: Rect): boolean {
  return a.x !== b.x || a.y !== b.y || a.width !== b.width || a.height !== b.height;
}
