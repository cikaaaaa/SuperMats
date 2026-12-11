import { test } from 'node:test';
import assert from 'node:assert/strict';
import { repeatFor } from '../src/viewer3d.js';

test('sphere gets twice the repeats around as up and down', () => {
  assert.deepEqual(repeatFor('sphere', 1), [2, 1]);
  assert.deepEqual(repeatFor('sphere', 3), [6, 3]);
  assert.deepEqual(repeatFor('cube', 2), [2, 2]);
  assert.deepEqual(repeatFor('plane', 0), [1, 1]);
});

test('zoom stays between the limits and the wheel zooms in steps', async () => {
  const { clampZoom, wheelZoom, cameraDistance, ZOOM_MIN, ZOOM_MAX } = await import('../src/viewer3d.js');
  assert.equal(clampZoom(10), ZOOM_MAX);
  assert.equal(clampZoom(0.1), ZOOM_MIN);
  assert.equal(clampZoom('x'), 1);
  assert.ok(wheelZoom(1, -100) > 1, 'wheel up zooms in');
  assert.ok(wheelZoom(1, 100) < 1, 'wheel down zooms out');
  assert.equal(wheelZoom(ZOOM_MAX, -1000), ZOOM_MAX);
  assert.ok(cameraDistance(ZOOM_MAX) > 1.3, 'camera stays outside the cube');
  assert.equal(cameraDistance(1), 4.2);
});

test('preview settings from storage are cleaned', async () => {
  const { defaultPreview, sanitizePreview } = await import('../src/preview-controls.js');
  assert.deepEqual(sanitizePreview(null), defaultPreview());
  const p = sanitizePreview({ zoom: 9, studio: 140, left: { on: true, color: '#FF0000', strength: -5 }, right: { color: 'red', on: 'yes' } });
  assert.equal(p.zoom, 3);
  assert.equal(p.studio, 100);
  assert.deepEqual(p.left, { on: true, color: '#ff0000', strength: 0 });
  assert.deepEqual(p.right, defaultPreview().right);
});
