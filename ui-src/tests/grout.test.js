import assert from 'node:assert/strict';
import test from 'node:test';
import {
  defaultGroutState, detectText, foundTileMm, groutName, groutParams, groutProblem, moduleText, sizeLabels,
} from '../src/grout.js';

const found = { found: true, width: 1000, height: 1000, width_mm: 1200, tile_px: [497, 248], tiles: [[0, 0, 1, 1], [1, 1, 2, 2]] };

test('tile size from the grout found', () => {
  assert.deepEqual(foundTileMm(found), [595, 300]);
  assert.equal(foundTileMm({ found: false }), null);
  assert.equal(foundTileMm(null), null);
  assert.equal(detectText(found), 'Found grout lines: 2 tiles, about 595 × 300 mm each.');
  assert.match(detectText({ found: false }), /No grout lines found/);
});

test('defaults follow what was found, saved settings win', () => {
  const s = defaultGroutState(found);
  assert.equal(s.tile_w, 595);
  assert.equal(s.remove_grout, true);
  assert.equal(defaultGroutState({ found: false }).remove_grout, false);
  const saved = defaultGroutState(found, { params: { tile_w: 200, pattern: 'herringbone', remove_grout: false, manual: { cols: 3, rows: 2 } }, origin: 'centre' });
  assert.equal(saved.tile_w, 200);
  assert.equal(saved.pattern, 'herringbone');
  assert.equal(saved.remove_grout, false);
  assert.deepEqual(saved.manual, { cols: 3, rows: 2 });
  assert.equal(saved.origin, 'centre');
});

test('params are clamped and cleaned', () => {
  const p = groutParams({ ...defaultGroutState(null), tile_w: '20000', joint: '-1', grout_color: 'red', pattern: 'zigzag', seed: 3.6 });
  assert.equal(p.tile_w, 5000);
  assert.equal(p.joint, 0);
  assert.equal(p.grout_color, '#b9b4aa');
  assert.equal(p.pattern, 'stack');
  assert.equal(p.seed, 4);
  assert.equal(p.manual, undefined);
  assert.deepEqual(groutParams({ ...defaultGroutState(null), manual: { cols: 4, rows: 0 } }).manual, { cols: 4, rows: 0 });
});

test('problems that stop OK', () => {
  const s = { ...defaultGroutState(null), new_name: 'Floor' };
  assert.equal(groutProblem(s), null);
  assert.match(groutProblem({ ...s, tile_w: 5 }), /between 10 and 5000/);
  assert.match(groutProblem({ ...s, joint: 60 }), /joint/);
  assert.match(groutProblem({ ...s, new_name: ' ' }), /name/);
  assert.match(groutProblem({ ...s, origin: 'point' }), /Pick in model/);
  assert.equal(groutProblem({ ...s, origin: 'point' }, { picked: true }), null);
});

test('names and labels', () => {
  assert.equal(groutName('Marble', { tile_w: 600, tile_h: 300, pattern: 'stack' }), 'Marble 600x300');
  assert.equal(groutName('Oak', { tile_w: 900, tile_h: 150, pattern: 'herringbone' }), 'Oak 900x150 herringbone');
  assert.deepEqual(sizeLabels('planks'), ['Plank length', 'Plank width']);
  assert.deepEqual(sizeLabels('half'), ['Tile width', 'Tile height']);
  assert.equal(moduleText({ width_mm: 1201.6, height_mm: 602, tiles: 2 }), 'One repeat: 1202 × 602 mm, 2 tiles.');
  assert.equal(moduleText(null), '');
});
