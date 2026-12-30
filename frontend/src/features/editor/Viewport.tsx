import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { PointerEvent as ReactPointerEvent } from 'react';
import type { AiSuggestion } from '../../api/ai';
import type { Annotation, Asset, Label } from '../../api/workspace';
import type { EditorMessages } from '../../locales/editor';
import { labelColor } from './colors';
import {
  centered, clamp, drawBox, fitted, fromPolygonPairs, insertVertex, inside, moveBox, movePolygon,
  moveVertex, pan, polygonArea, polygonBounds, rectClamped, removeVertex, resizeBox, toImage, toPolygonPairs, zoomAt,
} from './geometry';
import type { Handle, Point, Rect, Size, View } from './geometry';

export type Tool = 'select' | 'draw' | 'polygon' | 'hand';
export type ViewCommand = { action: 'fit' | 'actual' | 'in' | 'out'; serial: number };
export type PolygonCommand = { action: 'finish' | 'pop'; serial: number };

type Gesture = { pointer: number; start: Point } & (
  | { type: 'pan'; view: View }
  | { type: 'draw'; label: string }
  | { type: 'move'; box: Annotation }
  | { type: 'resize'; box: Annotation; grip: Handle }
  | { type: 'movePolygon'; box: Annotation; points: Point[] }
  | { type: 'moveVertex'; box: Annotation; points: Point[]; index: number }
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

function polygonAnnotation(base: Annotation, points: Point[], bounds: Size): Annotation {
  const rect = rectClamped(polygonBounds(points), bounds);
  return { ...base, ...rect, points: toPolygonPairs(points) };
}

function boxForGesture(gesture: Exclude<Gesture, { type: 'pan' }>, point: Point, bounds: Size): Annotation {
  const delta = { x: point.x - gesture.start.x, y: point.y - gesture.start.y };
  if (gesture.type === 'draw') return { ...drawBox(gesture.start, point, bounds), id: '', label_id: gesture.label };
  if (gesture.type === 'movePolygon') return polygonAnnotation(gesture.box, movePolygon(gesture.points, delta, bounds), bounds);
  if (gesture.type === 'moveVertex') return polygonAnnotation(gesture.box, moveVertex(gesture.points, gesture.index, point, bounds), bounds);
  const rect = gesture.type === 'move' ? moveBox(gesture.box, delta, bounds) : resizeBox(gesture.box, delta, gesture.grip, bounds);
  return { ...gesture.box, ...rect };
}

function svgPoints(points: [number, number][] | Point[]): string {
  return points.map((pt) => Array.isArray(pt) ? `${pt[0]},${pt[1]}` : `${pt.x},${pt.y}`).join(' ');
}

export function Viewport({ asset, src, boxes, suggestions = [], classes, activeLabel, selected, tool, space, visible, command, polygonCommand, cancel,
  aiPromptActive = false, onAiPromptPoint,
  onSelect, onEdit, onZoom, onDraftCount, text }: {
  asset: Asset; src: string; boxes: Annotation[]; suggestions?: AiSuggestion[]; classes: Label[]; activeLabel: string;
  selected: string; tool: Tool; space: boolean; visible: boolean; command: ViewCommand;
  polygonCommand?: PolygonCommand; cancel: number;
  aiPromptActive?: boolean; onAiPromptPoint?: (point: [number, number]) => void;
  onSelect: (id: string) => void; onEdit: (box: Annotation) => void; onZoom: (scale: number) => void;
  onDraftCount?: (count: number) => void; text: EditorMessages;
}) {
  const root = useRef<SVGSVGElement>(null);
  const gesture = useRef<Gesture | null>(null);
  const fitting = useRef(true);
  const dimensions = useRef<Size>({ width: 1, height: 1 });
  const viewRef = useRef<View>({ x: 0, y: 0, scale: 1 });
  const draftRef = useRef<Point[]>([]);
  const [viewport, setViewport] = useState<Size>(dimensions.current);
  const [view, setView] = useState<View>(viewRef.current);
  const [preview, setPreview] = useState<Annotation | null>(null);
  const [draftPoints, setDraftPoints] = useState<Point[]>([]);
  const [cursorPoint, setCursorPoint] = useState<Point | null>(null);
  const [loading, setLoading] = useState<'loading' | 'ready' | 'missing' | 'dimensions'>('loading');
  const bounds = { width: asset.width, height: asset.height };
  const ready = loading === 'ready' && viewport.width > 1 && viewport.height > 1;

  function updateDraft(next: Point[]) {
    draftRef.current = next;
    setDraftPoints(next);
    onDraftCount?.(next.length);
  }

  function finishDraftPolygon() {
    const points = draftRef.current;
    if (points.length < 3 || !activeLabel) return;
    const rect = rectClamped(polygonBounds(points), bounds);
    if (rect.width >= 1 && rect.height >= 1 && polygonArea(points) > 0) {
      onEdit({ id: crypto.randomUUID(), label_id: activeLabel, ...rect, points: toPolygonPairs(points) });
      updateDraft([]);
      setCursorPoint(null);
    }
  }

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
    if (!polygonCommand || polygonCommand.serial === 0) return;
    if (polygonCommand.action === 'finish') {
      finishDraftPolygon();
    } else if (polygonCommand.action === 'pop' && draftRef.current.length > 0) {
      updateDraft(draftRef.current.slice(0, -1));
    }
  }, [polygonCommand]);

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

  useEffect(() => {
    cancelPointer();
    updateDraft([]);
    setCursorPoint(null);
  }, [cancel, tool]);

  function start(event: ReactPointerEvent<SVGSVGElement>) {
    if (!ready || !event.isPrimary || event.button !== 0 || gesture.current) return;
    const screen = clientToSvg(event.currentTarget, event.clientX, event.clientY);
    if (!screen) return;
    const point = toImage(screen, viewRef.current);
    const target = (event.target as Element).closest<SVGElement>('[data-box]');
    const box = boxes.find((item) => item.id === target?.dataset.box);
    const grip = target?.dataset.handle as Handle | undefined;
    const vertexIndex = target?.dataset.vertex !== undefined ? Number(target.dataset.vertex) : undefined;
    const edgeIndex = target?.dataset.edge !== undefined ? Number(target.dataset.edge) : undefined;

    if (tool === 'hand' || space) {
      fitting.current = false;
      gesture.current = { type: 'pan', pointer: event.pointerId, start: screen, view: viewRef.current };
    } else if (aiPromptActive && onAiPromptPoint && inside(point, bounds)) {
      event.preventDefault();
      onAiPromptPoint([clamp(point.x, 0, bounds.width), clamp(point.y, 0, bounds.height)]);
      return;
    } else if (tool === 'draw' && activeLabel && inside(point, bounds)) {
      gesture.current = { type: 'draw', pointer: event.pointerId, start: point, label: activeLabel };
    } else if (tool === 'polygon' && activeLabel && inside(point, bounds)) {
      event.preventDefault();
      event.currentTarget.focus({ preventScroll: true });
      const clamped = { x: clamp(point.x, 0, bounds.width), y: clamp(point.y, 0, bounds.height) };
      const current = draftRef.current;
      if (current.length >= 3) {
        const first = current[0];
        const screenDist = Math.hypot((clamped.x - first.x) * viewRef.current.scale, (clamped.y - first.y) * viewRef.current.scale);
        if (screenDist <= 12 || event.detail >= 2) {
          finishDraftPolygon();
          return;
        }
      }
      const last = current.at(-1);
      if (last && Math.hypot(clamped.x - last.x, clamped.y - last.y) < 0.01) return;
      if (current.length < 500) updateDraft([...current, clamped]);
      return;
    } else if (tool === 'select' && box) {
      onSelect(box.id);
      if (box.points) {
        const polyPoints = fromPolygonPairs(box.points);
        if (vertexIndex !== undefined && Number.isInteger(vertexIndex)) {
          if (event.detail >= 2 && polyPoints.length > 3) {
            const reduced = removeVertex(polyPoints, vertexIndex);
            if (reduced) onEdit(polygonAnnotation(box, reduced, bounds));
            return;
          }
          gesture.current = { type: 'moveVertex', pointer: event.pointerId, start: point, box, points: polyPoints, index: vertexIndex };
        } else if (edgeIndex !== undefined && Number.isInteger(edgeIndex) && polyPoints.length < 500) {
          const inserted = insertVertex(polyPoints, edgeIndex, point, bounds);
          gesture.current = { type: 'moveVertex', pointer: event.pointerId, start: point, box, points: inserted, index: edgeIndex + 1 };
        } else {
          gesture.current = { type: 'movePolygon', pointer: event.pointerId, start: point, box, points: polyPoints };
        }
      } else {
        gesture.current = grip
          ? { type: 'resize', pointer: event.pointerId, start: point, box, grip }
          : { type: 'move', pointer: event.pointerId, start: point, box };
      }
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
    const screen = clientToSvg(event.currentTarget, event.clientX, event.clientY);
    if (!active) {
      if (tool === 'polygon' && ready && screen && !finish) {
        const pt = toImage(screen, viewRef.current);
        setCursorPoint(inside(pt, bounds) ? pt : null);
      }
      return;
    }
    if (active.pointer !== event.pointerId) return;
    if (!screen) { if (finish) cancelPointer(); return; }
    if (active.type === 'pan') {
      applyView(pan(active.view, { x: screen.x - active.start.x, y: screen.y - active.start.y }));
    } else {
      const candidate = boxForGesture(active, toImage(screen, viewRef.current), bounds);
      if (!finish) {
        setPreview(candidate);
      } else if (active.type === 'draw') {
        const box = { ...candidate, ...rectClamped(candidate, bounds) };
        if (box.width >= 1 && box.height >= 1) onEdit({ ...box, id: crypto.randomUUID() });
      } else if (active.type === 'movePolygon' || active.type === 'moveVertex') {
        const pts = candidate.points ? fromPolygonPairs(candidate.points) : [];
        if (pts.length >= 3 && polygonArea(pts) > 0 && candidate.width > 0 && candidate.height > 0 && polygonChanged(candidate, active.box)) {
          onEdit(candidate);
        }
      } else {
        const box = { ...candidate, ...rectClamped(candidate, bounds) };
        if (changed(box, active.box)) onEdit(box);
      }
    }
    if (finish) cancelPointer();
  }

  const labels = new Map(classes.map((label) => [label.id, label]));
  const renderBoxes = visible ? boxes.filter((box) => box.id !== preview?.id) : [];
  if (preview) renderBoxes.push(preview);
  const gripSize = 9 / view.scale;
  const vertexRadius = 5 / view.scale;
  const midpointRadius = 3.5 / view.scale;
  const fontSize = 12 / view.scale;
  const activeColor = activeLabel ? labelColor(activeLabel, labels.get(activeLabel)?.sort_order) : '#57d19b';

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
            if (box.points) {
              const pts = svgPoints(box.points);
              return <g key={box.id || 'preview'}>
                <polygon points={pts} fill="none" stroke="#101814" strokeOpacity=".92"
                  strokeWidth={active ? 5.5 : 4} strokeLinejoin="round" vectorEffect="non-scaling-stroke" pointerEvents="none" />
                <polygon className="annotation-box annotation-polygon" data-box={box.id} points={pts}
                  fill={color} fillOpacity={active ? .2 : .1} stroke={color} strokeWidth={active ? 2.8 : 2}
                  strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
                <text x={box.x + 3 / view.scale} y={box.y > fontSize * 1.4 ? box.y - 4 / view.scale : box.y + fontSize * 1.2}
                  fill={color} stroke="#151d1a" strokeWidth={3 / view.scale} paintOrder="stroke" strokeLinejoin="round"
                  pointerEvents="none" fontSize={fontSize}>{label?.name ?? text.unknownClass}</text>
                {active && tool === 'select' && box.points.map(([px, py], index) => {
                  const [nx, ny] = box.points![(index + 1) % box.points!.length];
                  return <g key={index}>
                    <circle className="polygon-midpoint" data-box={box.id} data-edge={index}
                      cx={(px + nx) / 2} cy={(py + ny) / 2} r={midpointRadius}
                      fill="#ffffff" fillOpacity=".85" stroke={color} strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
                    <circle className="polygon-vertex" data-box={box.id} data-vertex={index}
                      cx={px} cy={py} r={vertexRadius}
                      fill={color} stroke="#142a24" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
                  </g>;
                })}
              </g>;
            }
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
          {visible && suggestions.map((sug) => {
            const p = sug.payload;
            const labelName = sug.mapped_label_id ? (labels.get(sug.mapped_label_id)?.name ?? sug.suggested_label) : sug.suggested_label;
            const badge = `AI · ${labelName} ${Math.round(sug.confidence * 100)}%`;
            const pts = Array.isArray(p.points) ? (p.points as [number, number][]) : null;
            if (pts && pts.length >= 3) {
              const sx = typeof p.x === 'number' ? p.x : pts[0][0];
              const sy = typeof p.y === 'number' ? p.y : pts[0][1];
              return <g key={`ai-${sug.id}`} pointerEvents="none">
                <polygon points={svgPoints(pts)} fill="#3ea882" fillOpacity=".14" stroke="#3ea882"
                  strokeWidth={2.4} strokeDasharray="6 4" vectorEffect="non-scaling-stroke" />
                <text x={sx + 3 / view.scale} y={sy > fontSize * 1.4 ? sy - 4 / view.scale : sy + fontSize * 1.2}
                  fill="#9ce2be" stroke="#101814" strokeWidth={3 / view.scale} paintOrder="stroke" fontSize={fontSize}>{badge}</text>
              </g>;
            }
            if (typeof p.x === 'number' && typeof p.y === 'number' && typeof p.width === 'number' && typeof p.height === 'number') {
              return <g key={`ai-${sug.id}`} pointerEvents="none">
                <rect x={p.x} y={p.y} width={p.width} height={p.height} fill="#3ea882" fillOpacity=".1"
                  stroke="#3ea882" strokeWidth={2.4} strokeDasharray="6 4" vectorEffect="non-scaling-stroke" />
                <text x={p.x + 3 / view.scale} y={p.y > fontSize * 1.4 ? p.y - 4 / view.scale : p.y + fontSize * 1.2}
                  fill="#9ce2be" stroke="#101814" strokeWidth={3 / view.scale} paintOrder="stroke" fontSize={fontSize}>{badge}</text>
              </g>;
            }
            return null;
          })}
          {draftPoints.length > 0 && <g pointerEvents="none">
            {draftPoints.length >= 3 && <polygon points={svgPoints(draftPoints)} fill={activeColor} fillOpacity=".15" stroke="none" />}
            <polyline points={svgPoints(draftPoints)} fill="none" stroke="#101814" strokeWidth={4.5} strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
            <polyline points={svgPoints(draftPoints)} fill="none" stroke={activeColor} strokeWidth={2.5} strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
            {cursorPoint && <line x1={draftPoints.at(-1)!.x} y1={draftPoints.at(-1)!.y} x2={cursorPoint.x} y2={cursorPoint.y}
              stroke={activeColor} strokeWidth={2} strokeDasharray="5 4" vectorEffect="non-scaling-stroke" />}
            {draftPoints.map((pt, index) => <circle key={index} cx={pt.x} cy={pt.y}
              r={(index === 0 && draftPoints.length >= 3 ? 7 : 4.5) / view.scale}
              fill={index === 0 && draftPoints.length >= 3 ? '#ffffff' : activeColor}
              stroke={index === 0 && draftPoints.length >= 3 ? activeColor : '#101814'}
              strokeWidth={index === 0 && draftPoints.length >= 3 ? 2.5 : 1.5} vectorEffect="non-scaling-stroke" />)}
          </g>}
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

function polygonChanged(a: Annotation, b: Annotation): boolean {
  if (!a.points || !b.points || a.points.length !== b.points.length) return true;
  return a.points.some((pt, i) => pt[0] !== b.points![i][0] || pt[1] !== b.points![i][1]);
}
