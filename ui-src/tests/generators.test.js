import { test } from 'node:test';
import assert from 'node:assert/strict';
import { canCreate, defaultGeneratorState, generatorRequest, kindInfo, MATERIAL_KINDS, realSizeText } from '../src/generators.js';

test('each kind has defaults for all its fields', () => {
  for (const info of MATERIAL_KINDS) {
    const s = defaultGeneratorState(info.kind);
    assert.equal(s.kind, info.kind);
    for (const f of info.fields) assert.equal(s.params[f.key], f.value);
  }
  assert.equal(kindInfo('nope').kind, 'tiles');
});

test('request carries seed, size and destinations', () => {
  const s = { ...defaultGeneratorState('brick'), seed: 42, size: '4096', to_library: true, category: 'Walls' };
  const req = generatorRequest(s);
  assert.equal(req.params.seed, 42);
  assert.equal(req.params.rows, 10);
  assert.equal(req.size, 4096);
  assert.deepEqual([req.to_model, req.to_library, req.category], [true, true, 'Walls']);
  assert.equal(req.src, undefined);
});

test('picture materials send the picture and its real width', () => {
  const s = { ...defaultGeneratorState('image'), src: 'C:/p/oak.jpg', width_mm: 600, name: 'Oak' };
  const req = generatorRequest(s);
  assert.equal(req.src, 'C:/p/oak.jpg');
  assert.equal(req.params.width_mm, 600);
});

test('create needs a name, a destination and (for pictures) a file', () => {
  assert.ok(canCreate(defaultGeneratorState('tiles')));
  assert.ok(!canCreate({ ...defaultGeneratorState('tiles'), name: ' ' }));
  assert.ok(!canCreate({ ...defaultGeneratorState('tiles'), to_model: false }));
  assert.ok(!canCreate({ ...defaultGeneratorState('image'), name: 'x' }));
  assert.equal(realSizeText(1200), '1.20 m wide');
  assert.equal(realSizeText(2000), '2 m wide');
  assert.equal(realSizeText(600), '600 mm wide');
});
