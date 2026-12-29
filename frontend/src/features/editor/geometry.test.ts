import { describe, expect, it } from 'vitest';
import { centered, drawBox, fitted, inside, moveBox, pan, resizeBox, toImage, toViewport, zoomAt } from './geometry';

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
});
