import { test } from 'node:test';
import assert from 'node:assert/strict';
import { repeatFor } from '../src/viewer3d.js';

test('sphere gets twice the repeats around as up and down', () => {
  assert.deepEqual(repeatFor('sphere', 1), [2, 1]);
  assert.deepEqual(repeatFor('sphere', 3), [6, 3]);
  assert.deepEqual(repeatFor('cube', 2), [2, 2]);
  assert.deepEqual(repeatFor('plane', 0), [1, 1]);
});
