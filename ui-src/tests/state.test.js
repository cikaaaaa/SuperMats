import { test } from 'node:test';
import assert from 'node:assert/strict';
import { coerceValue, engineText, optionLabel, resolveTheme } from '../src/state.js';

test('coerceValue restores numbers and booleans from select strings', () => {
  assert.equal(coerceValue([1024, 8192], '8192'), 8192);
  assert.equal(coerceValue([true, false], 'false'), false);
  assert.equal(coerceValue(['a'], 'zzz'), 'zzz');
});

test('engineText describes each state', () => {
  assert.equal(engineText({ state: 'running', version: '0.1.0' }), 'Image engine 0.1.0 running');
  assert.match(engineText({ state: 'error', message: 'boom' }), /boom/);
  assert.match(engineText({ state: 'starting' }), /starting/);
  assert.match(engineText({ state: 'outdated', version: '0.2.0', expected: '0.4.0' }), /Old image engine 0.2.0.*0.4.0/);
});

test('optionLabel gives friendly names', () => {
  assert.equal(optionLabel('processing.max_texture_px', 8192), '8192 px (8K)');
  assert.equal(optionLabel('ui.theme', 'system'), 'Same as Windows');
  assert.equal(optionLabel('unknown', 5), '5');
});

test('resolveTheme follows the system when set to system', () => {
  assert.equal(resolveTheme('system', true), 'dark');
  assert.equal(resolveTheme('system', false), 'light');
  assert.equal(resolveTheme('light', true), 'light');
});
