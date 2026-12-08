import { test } from 'node:test';
import assert from 'node:assert/strict';
import { aiText, coerceValue, engineText, optionLabel, QUALITY_FROM_SETTING, resolveTheme } from '../src/state.js';

test('coerceValue restores numbers and booleans from select strings', () => {
  assert.equal(coerceValue([1024, 8192], '8192'), 8192);
  assert.equal(coerceValue([true, false], 'false'), false);
  assert.equal(coerceValue(['a'], 'zzz'), 'zzz');
});

test('engineText describes each state', () => {
  assert.equal(engineText({ state: 'running', version: '0.1.0' }), 'Image engine 0.1.0 running');
  assert.match(engineText({ state: 'error', message: 'boom' }), /boom/);
  assert.match(engineText({ state: 'starting' }), /starting/);
  assert.match(engineText({ state: 'outdated', version: '0.2.0', expected: '0.10.0' }), /Old image engine 0.2.0.*0.10.0/);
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

test('aiText describes Local AI availability, device and test result', () => {
  assert.match(aiText(null), /checking/);
  assert.match(aiText({ testing: true }), /testing/);
  assert.match(aiText({ available: false, reason: 'AI model file missing' }), /not available.*model file missing.*Basic/);
  assert.match(aiText({ available: true, gpu: true }), /graphics card/);
  assert.match(aiText({ available: true, gpu: false }), /processor/);
  assert.match(aiText({ available: true, device: 'gpu', tested: true, ok: true, load_seconds: 0.8, tile_seconds: 0.05 }), /loaded in 0.8s, 0.05s per 128 px tile/);
});

test('quality setting maps to the upscale quality', () => {
  assert.deepEqual(QUALITY_FROM_SETTING, { best: 'auto', local: 'ai', basic: 'basic' });
  assert.match(optionLabel('processing.quality', 'best'), /Best available/);
  assert.equal(optionLabel('ai.device', 'cpu'), 'Processor only');
});
