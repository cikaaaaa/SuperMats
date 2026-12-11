import { test } from 'node:test';
import assert from 'node:assert/strict';
import { buildSteps, canApply, defaultProcessState, defaultPbrState, dragCrop, MIN_CROP_SIZE, pbrRequest, progressText, resultText, roundCrop, undoTitle } from '../src/processing.js';
import { libraryCountText, librarySizeText, tagsText } from '../src/library.js';

test('default state has nothing to apply', () => {
  const s = defaultProcessState();
  assert.deepEqual(buildSteps(s), []);
  assert.equal(canApply(s), false);
  assert.equal(canApply({ ...s, format: 'jpg' }), true);
  assert.equal(undoTitle(s), 'Convert Texture');
});

test('builds steps in order', () => {
  const s = { ...defaultProcessState(), size: 'upscale', upscale: 4, seamless: true, brightness: '10', rotate: '90', crop: { left: 10, top: 0, right: 10, bottom: 0 } };
  const ops = buildSteps(s).map((x) => x.op);
  assert.deepEqual(ops, ['crop', 'rotate', 'upscale', 'seamless', 'adjust']);
  assert.deepEqual(buildSteps(s)[2], { op: 'upscale', factor: 4, quality: 'auto' });
  assert.equal(buildSteps({ ...s, upscaleQuality: 'basic' })[2].quality, 'basic');
  assert.equal(buildSteps({ ...s, sharpenAmount: 70 })[2].enhance, undefined);
  assert.equal(buildSteps({ ...s, sharpenDetails: true, sharpenAmount: 70 })[2].enhance, 70);
  assert.equal(buildSteps({ ...s, sharpenDetails: true, sharpenAmount: 0 })[2].enhance, undefined);
  const crop = buildSteps(s)[0];
  assert.equal(crop.left, 0.1);
  assert.equal(crop.right, 0.9);
  assert.equal(buildSteps(s)[4].brightness, 10);
  assert.equal(undoTitle(s), 'Process Texture');
});

test('resize and randomize', () => {
  const s = { ...defaultProcessState(), size: 'resize', resizeTo: '4096', randomize: true, seed: 5 };
  assert.deepEqual(buildSteps(s), [{ op: 'resize', max_side: 4096 }, { op: 'randomize', seed: 5, strength: 50 }]);
  assert.equal(undoTitle(s), 'Resize + Randomize');
});

test('result text', () => {
  assert.equal(resultText(null), '');
  assert.equal(resultText({ source_size: [1024, 512], result_size: [2048, 1024], limited: false }), '1024×512 px → 2048×1024 px');
  assert.match(resultText({ source_size: [4096, 4096], result_size: [8192, 8192], limited: true }, 8192), /limited to 8192/);
});

test('library text helpers', () => {
  assert.equal(librarySizeText({ px_w: 1024, px_h: 512, width_mm: 2000, height_mm: 1000 }), '1024×512 px · 2 m × 1 m');
  assert.equal(librarySizeText({ width_mm: 500 }), '500 mm');
  assert.equal(librarySizeText({}), 'Colour only');
  assert.equal(tagsText(['a', 'b']), 'a, b');
  assert.equal(libraryCountText(2, 5), '2 of 5 materials');
  assert.equal(libraryCountText(1, 1), '1 material');
});

test('seamless step carries mode', () => {
  const s = { ...defaultProcessState(), seamless: true, seamlessMode: 'organic' };
  assert.deepEqual(buildSteps(s), [{ op: 'seamless', blend: 25, mode: 'organic', seed: 1 }]);
});

test('pbr request converts percentages and picks maps', () => {
  const s = { ...defaultPbrState(), maps: { normal: true, roughness: false, ao: true }, metallic: 40 };
  const req = pbrRequest(s);
  assert.deepEqual(req.maps, ['normal', 'ao']);
  assert.equal(req.params.roughness_base, 0.7);
  assert.equal(req.params.ao_strength, 0.5);
  assert.equal(req.metallic, 0.4);
  assert.equal(progressText(0.456, 'normal'), '46% · normal');
});

test('smart seamless sends lighting, spots and join offset', () => {
  const s = { ...defaultProcessState(), seamless: true, offsetX: 50, spots: 30 };
  const step = buildSteps(s).find((st) => st.op === 'seamless');
  assert.deepEqual(step, { op: 'seamless', blend: 25, mode: 'smart', seed: 1, lighting: 60, spots: 30, offset_x: 0.5, offset_y: 0 });
  const organic = buildSteps({ ...s, seamlessMode: 'organic' }).find((st) => st.op === 'seamless');
  assert.equal(organic.offset_x, undefined);
});

test('avoid repeats replaces seamless (it tiles by itself)', () => {
  const steps = buildSteps({ ...defaultProcessState(), seamless: true, noRepeat: true, noRepeatFactor: '3', seed: 9 });
  assert.deepEqual(steps.map((st) => st.op), ['norepeat']);
  assert.deepEqual(steps[0], { op: 'norepeat', factor: 3, seed: 9, lighting: 60, spots: 0 });
  assert.equal(undoTitle({ ...defaultProcessState(), noRepeat: true }), 'Avoid Repeats');
});

test('crop box moves within the image and keeps a minimum size', () => {
  const none = { left: 0, top: 0, right: 0, bottom: 0 };
  assert.deepEqual(dragCrop(none, 'move', 10, 10), none, 'full image cannot move');
  const c = dragCrop(none, 'se', -40, -30);
  assert.deepEqual(c, { left: 0, top: 0, right: 40, bottom: 30 });
  assert.deepEqual(dragCrop(c, 'move', 25, 50), { left: 25, top: 30, right: 15, bottom: 0 });
  const tiny = dragCrop(c, 'nw', 90, 90);
  assert.equal(100 - tiny.left - tiny.right, MIN_CROP_SIZE);
  assert.equal(100 - tiny.top - tiny.bottom, MIN_CROP_SIZE);
  assert.deepEqual(roundCrop({ left: 1.234, top: 0, right: 2.25, bottom: 0 }), { left: 1.2, top: 0, right: 2.3, bottom: 0 });
});

test('every map has a tip for every renderer', async () => {
  const { MAP_TIPS, RENDERERS, mapTip } = await import('../src/processing.js');
  for (const kind of Object.keys(MAP_TIPS)) {
    for (const [renderer] of RENDERERS) {
      const tip = mapTip(kind, renderer);
      assert.ok(tip.title && tip.what && tip.where, `${kind}/${renderer}`);
    }
  }
  assert.match(mapTip('normal', 'twinmotion').where, /DirectX/);
  assert.equal(mapTip('roughness', 'unknown').where, MAP_TIPS.roughness.slots.sketchup);
  assert.equal(mapTip('nope', 'vray'), null);
});
