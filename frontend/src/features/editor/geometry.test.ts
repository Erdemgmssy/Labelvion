import { describe, expect, it } from 'vitest';
import {
  centered, drawBox, fitted, fromPolygonPairs, insertVertex, inside, moveBox, movePolygon,
  moveVertex, pan, polygonArea, polygonBounds, removeVertex, resizeBox, toImage, toPolygonPairs, toViewport, zoomAt,
} from './geometry';

describe('canonical image coordinates', () => {
  it.each([{ width: 640, height: 480 }, { width: 480, height: 640 }, { width: 320, height: 320 }, { width: 6000, height: 4300 }])(
    'fits and round-trips $width × $height including its letterboxing', (image) => {
      const viewport = { width: 713.5, height: 421.25 };
      const fit = fitted(viewport, image);
      const center = { x: image.width / 2, y: image.height / 2 };
      expect(toViewport(center, fit).x).toBeCloseTo(viewport.width / 2);
      expect(toViewport(center, fit).y).toBeCloseTo(viewport.height / 2);
      expect(inside(toImage({ x: fit.x - .01, y: fit.y }, fit), image)).toBe(false);
      const point = { x: 31.6788, y: 80.1256 };
      const roundtrip = toImage(toViewport(point, fit), fit);
      expect(roundtrip.x).toBeCloseTo(point.x, 10);
      expect(roundtrip.y).toBeCloseTo(point.y, 10);
    },
  );

  it('keeps cursor-anchored zoom and independent pan/actual-size accurate', () => {
    const image = { width: 440, height: 180 };
    const viewport = { width: 400, height: 300 };
    const fit = fitted(viewport, image);
    const cursor = { x: 257, y: 117 };
    const point = toImage(cursor, fit);
    const zoomed = zoomAt(fit, cursor, 3.7);
    expect(toImage(cursor, zoomed)).toEqual(point);
    const moved = pan(zoomed, { x: -48, y: 15 });
    expect(toViewport(point, moved).x).toBeCloseTo(209);
    expect(toViewport(point, moved).y).toBeCloseTo(132);
    expect(centered(viewport, image, 1)).toEqual({ x: -20, y: 60, scale: 1 });
  });

  it.each([
    [{ x: -3, y: -7 }, { x: 0, y: 0, width: 30, height: 20 }],
    [{ x: 115, y: -7 }, { x: 30, y: 0, width: 70, height: 20 }],
    [{ x: -3, y: 130 }, { x: 0, y: 20, width: 30, height: 80 }],
    [{ x: 115, y: 130 }, { x: 30, y: 20, width: 70, height: 80 }],
  ])('draws in every direction and clamps to bounds', (end, expected) => {
    expect(drawBox({ x: 30, y: 20 }, end, { width: 100, height: 100 })).toEqual(expected);
  });

  it('moves corners and edges without shrinking the moved box or crossing opposite handles', () => {
    const bounds = { width: 50, height: 40 };
    const box = { x: 8.25, y: 9.5, width: 12.75, height: 10.5 };
    expect(moveBox(box, { x: 70, y: -19 }, bounds)).toEqual({ ...box, x: 37.25, y: 0 });
    expect(resizeBox(box, { x: 3, y: 90 }, 'e', bounds)).toEqual({ ...box, width: 15.75 });
    expect(resizeBox(box, { x: 90, y: 90 }, 'nw', bounds)).toEqual({ x: 20, y: 19, width: 1, height: 1 });
    expect(resizeBox(box, { x: 90, y: 90 }, 'se', bounds)).toEqual({ x: 8.25, y: 9.5, width: 41.75, height: 30.5 });
  });

  it.each([
    { image: { width: 840, height: 420 }, viewport: { width: 963, height: 552 }, dpr: 1 },
    { image: { width: 480, height: 720 }, viewport: { width: 622, height: 481 }, dpr: 1.5 },
    { image: { width: 520, height: 520 }, viewport: { width: 371, height: 415 }, dpr: 2 },
  ])('preserves a known circular object bound after fitting, zooming, panning and screen scaling (DPR $dpr)', ({ image, viewport, dpr }) => {
    const radius = Math.round(Math.min(image.width, image.height) * .15);
    const center = { x: Math.round(image.width * .49), y: Math.round(image.height * .51) };
    const expected = { x: center.x - radius, y: center.y - radius, width: 2 * radius + 1, height: 2 * radius + 1 };
    const fit = fitted(viewport, image);
    const enlarged = pan(zoomAt(fit, toViewport(center, fit), fit.scale * 1.44), { x: 35, y: -18 });
    for (const view of [fit, enlarged]) {
      const fromRaster = (x: number, y: number) => toImage({ x: x / dpr, y: y / dpr }, view);
      const start = fromRaster((view.x + expected.x * view.scale) * dpr, (view.y + expected.y * view.scale) * dpr);
      const end = fromRaster((view.x + (expected.x + expected.width) * view.scale) * dpr,
        (view.y + (expected.y + expected.height) * view.scale) * dpr);
      const recovered = drawBox(start, end, image);
      expect(recovered.x).toBeCloseTo(expected.x, 10);
      expect(recovered.y).toBeCloseTo(expected.y, 10);
      expect(recovered.width).toBeCloseTo(expected.width, 10);
      expect(recovered.height).toBeCloseTo(expected.height, 10);
    }
  });

  it('computes polygon bounds, area, clamped moves, vertex edits and edge insertion/removal', () => {
    const bounds = { width: 100, height: 80 };
    const triangle = [{ x: 10, y: 10 }, { x: 50, y: 10 }, { x: 30, y: 50 }];
    expect(polygonBounds(triangle)).toEqual({ x: 10, y: 10, width: 40, height: 40 });
    expect(polygonArea(triangle)).toBeCloseTo(800, 10);

    const moved = movePolygon(triangle, { x: 80, y: -30 }, bounds);
    expect(polygonBounds(moved)).toEqual({ x: 60, y: 0, width: 40, height: 40 });

    const reshaped = moveVertex(triangle, 2, { x: 120, y: 95 }, bounds);
    expect(reshaped[2]).toEqual({ x: 100, y: 80 });

    const quad = insertVertex(triangle, 0, { x: 30, y: 5 }, bounds);
    expect(quad).toHaveLength(4);
    expect(quad[1]).toEqual({ x: 30, y: 5 });

    expect(removeVertex(triangle, 0)).toBeNull();
    const backToTriangle = removeVertex(quad, 1);
    expect(backToTriangle).toEqual(triangle);

    expect(fromPolygonPairs(toPolygonPairs(triangle))).toEqual(triangle);
  });
});
