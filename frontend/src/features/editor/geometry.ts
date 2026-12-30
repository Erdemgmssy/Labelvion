export interface Point { x: number; y: number }
export interface Size { width: number; height: number }
export interface Rect extends Point, Size {}
export interface View extends Point { scale: number }
export type Handle = 'n' | 'ne' | 'e' | 'se' | 's' | 'sw' | 'w' | 'nw';

export function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

export function toImage(point: Point, view: View): Point {
  return { x: (point.x - view.x) / view.scale, y: (point.y - view.y) / view.scale };
}

export function toViewport(point: Point, view: View): Point {
  return { x: view.x + point.x * view.scale, y: view.y + point.y * view.scale };
}

export function centered(viewport: Size, image: Size, scale: number): View {
  return { x: (viewport.width - image.width * scale) / 2, y: (viewport.height - image.height * scale) / 2, scale };
}

export function fitted(viewport: Size, image: Size): View {
  const scale = Math.min(viewport.width / image.width, viewport.height / image.height);
  return centered(viewport, image, scale);
}

export function zoomAt(view: View, cursor: Point, scale: number): View {
  const image = toImage(cursor, view);
  return { x: cursor.x - image.x * scale, y: cursor.y - image.y * scale, scale };
}

export function pan(view: View, delta: Point): View {
  return { ...view, x: view.x + delta.x, y: view.y + delta.y };
}

export function inside(point: Point, bounds: Size): boolean {
  return point.x >= 0 && point.y >= 0 && point.x <= bounds.width && point.y <= bounds.height;
}

export function drawBox(start: Point, end: Point, bounds: Size): Rect {
  const x = clamp(end.x, 0, bounds.width);
  const y = clamp(end.y, 0, bounds.height);
  return { x: Math.min(start.x, x), y: Math.min(start.y, y), width: Math.abs(x - start.x), height: Math.abs(y - start.y) };
}

export function moveBox(box: Rect, delta: Point, bounds: Size): Rect {
  return { x: clamp(box.x + delta.x, 0, bounds.width - box.width), y: clamp(box.y + delta.y, 0, bounds.height - box.height), width: box.width, height: box.height };
}

export function resizeBox(box: Rect, delta: Point, grip: Handle, bounds: Size): Rect {
  let left = box.x;
  let right = box.x + box.width;
  let top = box.y;
  let bottom = box.y + box.height;
  const minWidth = Math.min(1, box.width);
  const minHeight = Math.min(1, box.height);
  if (grip.includes('w')) left = clamp(left + delta.x, 0, right - minWidth);
  if (grip.includes('e')) right = clamp(right + delta.x, left + minWidth, bounds.width);
  if (grip.includes('n')) top = clamp(top + delta.y, 0, bottom - minHeight);
  if (grip.includes('s')) bottom = clamp(bottom + delta.y, top + minHeight, bounds.height);
  return { x: left, y: top, width: right - left, height: bottom - top };
}

export function rectClamped(rect: Rect, bounds: Size): Rect {
  return { ...rect, width: Math.min(rect.width, bounds.width - rect.x), height: Math.min(rect.height, bounds.height - rect.y) };
}

export function polygonBounds(points: Point[]): Rect {
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const point of points) {
    if (point.x < minX) minX = point.x;
    if (point.y < minY) minY = point.y;
    if (point.x > maxX) maxX = point.x;
    if (point.y > maxY) maxY = point.y;
  }
  return { x: minX, y: minY, width: maxX - minX, height: maxY - minY };
}

export function polygonArea(points: Point[]): number {
  if (points.length < 3) return 0;
  let sum = 0;
  for (let i = 0; i < points.length; i += 1) {
    const a = points[i];
    const b = points[(i + 1) % points.length];
    sum += a.x * b.y - b.x * a.y;
  }
  return Math.abs(sum) * 0.5;
}

export function movePolygon(points: Point[], delta: Point, bounds: Size): Point[] {
  const rect = polygonBounds(points);
  const dx = clamp(delta.x, -rect.x, bounds.width - (rect.x + rect.width));
  const dy = clamp(delta.y, -rect.y, bounds.height - (rect.y + rect.height));
  return points.map((point) => ({ x: clamp(point.x + dx, 0, bounds.width), y: clamp(point.y + dy, 0, bounds.height) }));
}

export function moveVertex(points: Point[], index: number, target: Point, bounds: Size): Point[] {
  const clamped = { x: clamp(target.x, 0, bounds.width), y: clamp(target.y, 0, bounds.height) };
  return points.map((point, current) => current === index ? clamped : point);
}

export function insertVertex(points: Point[], afterIndex: number, target: Point, bounds: Size): Point[] {
  const clamped = { x: clamp(target.x, 0, bounds.width), y: clamp(target.y, 0, bounds.height) };
  return [...points.slice(0, afterIndex + 1), clamped, ...points.slice(afterIndex + 1)];
}

export function removeVertex(points: Point[], index: number): Point[] | null {
  if (points.length <= 3) return null;
  const next = points.filter((_, current) => current !== index);
  const rect = polygonBounds(next);
  return rect.width > 0 && rect.height > 0 && polygonArea(next) > 0 ? next : null;
}

export function toPolygonPairs(points: Point[]): [number, number][] {
  return points.map((point) => [point.x, point.y]);
}

export function fromPolygonPairs(pairs: [number, number][]): Point[] {
  return pairs.map(([x, y]) => ({ x, y }));
}
