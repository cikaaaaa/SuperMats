import { test } from 'node:test';
import assert from 'node:assert/strict';
import { duplicateText, filterAndSort, summary, textureText, usageText } from '../src/materials.js';

const items = [
  { name: 'Brick 10', uses: 3, textured: true, texture: { file: 'brick.jpg', px: [1024, 1024], size_text: '1m × 1m' } },
  { name: 'brick 2', uses: 0, textured: true, texture: { file: 'b2.png', px: [4096, 4096], size_text: '2m × 2m' } },
  { name: 'Glass', uses: 7, textured: false, texture: null },
];

test('sorts by name naturally and case-insensitively', () => {
  assert.deepEqual(filterAndSort(items).map((i) => i.name), ['brick 2', 'Brick 10', 'Glass']);
});

test('sorts by uses, unused first and texture size', () => {
  assert.equal(filterAndSort(items, '', 'uses')[0].name, 'Glass');
  assert.equal(filterAndSort(items, '', 'unused')[0].name, 'brick 2');
  assert.equal(filterAndSort(items, '', 'size')[0].name, 'brick 2');
});

test('filters by name or texture file', () => {
  assert.deepEqual(filterAndSort(items, 'GLA').map((i) => i.name), ['Glass']);
  assert.deepEqual(filterAndSort(items, 'b2.png').map((i) => i.name), ['brick 2']);
});

test('does not change the original array', () => {
  filterAndSort(items, '', 'uses');
  assert.equal(items[0].name, 'Brick 10');
});

test('text helpers', () => {
  assert.equal(usageText(0), 'Not used');
  assert.equal(usageText(1), 'Used once');
  assert.equal(usageText(5), 'Used 5×');
  assert.equal(textureText(null), 'Colour only');
  assert.equal(textureText(items[0].texture), 'brick.jpg · 1024×1024 px · 1m × 1m');
  assert.equal(summary(items), '3 materials · 2 textured · 1 unused');
  assert.equal(duplicateText([['a', 'b', 'c']]), '2 duplicate materials found in 1 group');
  assert.equal(duplicateText([]), '');
});

test('materials of the SketchUp selection come first or alone', async () => {
  const { withPicked, pickedText } = await import('../src/materials.js');
  const list = [{ name: 'A' }, { name: 'B' }, { name: 'C' }];
  assert.deepEqual(withPicked(list, ['C', 'A']).map((i) => i.name), ['C', 'A', 'B']);
  assert.deepEqual(withPicked(list, ['C', 'A'], true).map((i) => i.name), ['C', 'A']);
  assert.deepEqual(withPicked(list, []).map((i) => i.name), ['A', 'B', 'C']);
  assert.equal(pickedText(1, 'selection'), 'In your selection: 1 material');
  assert.equal(pickedText(1, 'current'), 'Picked in SketchUp');
});
