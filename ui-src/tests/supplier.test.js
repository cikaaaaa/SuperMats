import assert from 'node:assert/strict';
import test from 'node:test';
import {
  boxFromDrag, cornersOf, createRequest, defaultEnlarge, dragBox, fileStem, materialName, moveCorner,
  pictureText, reviewFromProduct, sizesText, supplierTags,
} from '../src/supplier.js';

test('picture and size texts', () => {
  assert.equal(pictureText({ width: 1220, height: 2440, width_mm: 1220 }), '1220 × 2440 px, 1.22 m wide');
  assert.equal(pictureText({ width: 300, height: 200, width_mm: 600 }), '300 × 200 px, 600 mm wide');
  assert.equal(pictureText({ width: 300, height: 200 }), '300 × 200 px');
  assert.equal(sizesText([[2440, 1220], [3660, 1830]]), '2440 × 1220 mm, 3660 × 1830 mm');
});

test('names and tags', () => {
  assert.equal(materialName('M30104', 'Papilla Beech'), 'M30104 Papilla Beech');
  assert.equal(materialName(null, null), 'Supplier material');
  assert.equal(supplierTags({ supplier: 'maica.com.my', code: 'M30104', finish: 'Moderas [MD]' }), 'maica.com.my, m30104, moderas [md]');
  assert.equal(fileStem('C:\\cat\\vera laminates.pdf'), 'vera laminates');
});

test('dragging a box keeps it inside the page and not too small', () => {
  assert.deepEqual(dragBox([10, 10, 50, 40], 'move', -30, 5, 200, 100), [0, 15, 50, 40]);
  assert.deepEqual(dragBox([10, 10, 50, 40], 'se', 500, 500, 200, 100), [10, 10, 190, 90]);
  assert.deepEqual(dragBox([10, 10, 50, 40], 'nw', 100, 0, 200, 100), [52, 10, 8, 40]);
});

test('drawing a box in any direction', () => {
  assert.deepEqual(boxFromDrag(50, 60, 10, 20, 100, 100), [10, 20, 40, 40]);
  assert.equal(boxFromDrag(10, 10, 12, 50, 100, 100), null);
});

test('corners for straightening', () => {
  const c = cornersOf([10, 20, 30, 40]);
  assert.deepEqual(c, [[10, 20], [40, 20], [40, 60], [10, 60]]);
  assert.deepEqual(moveCorner(c, 2, 100, 5, 60, 80)[2], [60, 65]);
});

test('small pictures are enlarged by default', () => {
  assert.equal(defaultEnlarge(140, 115, true), 'ai');
  assert.equal(defaultEnlarge(140, 115, false), 'basic');
  assert.equal(defaultEnlarge(1220, 2440, true), 'none');
});

test('review entries and create requests', () => {
  const page = { ok: true, code: 'M30104', name: 'Papilla Beech', supplier: 'maica.com.my',
    pictures: [{ path: 'C:/w/a.jpg', preview: 'data:', width: 1220, height: 2440, width_mm: 1220 }] };
  const item = reviewFromProduct(page);
  assert.equal(item.name, 'M30104 Papilla Beech');
  assert.equal(item.width_mm, 1220);
  assert.ok(item.width_known);
  assert.equal(reviewFromProduct({ ok: false }), null);
  const req = createRequest(item, { to_model: false, to_library: true, category: 'Laminates' });
  assert.equal(req.kind, 'image');
  assert.equal(req.params.width_mm, 1220);
  assert.equal(req.size, 2048);
  assert.equal(req.source, 'maica.com.my');
  assert.equal(req.tags, 'maica.com.my, m30104');
  assert.equal(req.to_model, false);
});
