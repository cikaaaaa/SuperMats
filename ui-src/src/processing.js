// Pure helpers for the processing sheet (unit-tested with node:test).

export const SIZE_CHOICES = [1024, 2048, 4096, 8192];

export function defaultProcessState() {
  return {
    size: 'keep', // keep | resize | upscale
    resizeTo: 2048,
    upscale: 2,
    brightness: 0,
    contrast: 0,
    saturation: 0,
    hue: 0,
    rotate: 0,
    flipH: false,
    flipV: false,
    crop: { left: 0, top: 0, right: 0, bottom: 0 }, // percent cut from each edge
    seamless: false,
    blend: 25,
    randomize: false,
    strength: 50,
    seed: 1,
    format: 'auto',
    quality: 90,
  };
}

const num = (v) => Number(v) || 0;

// Engine steps for a sheet state, in a fixed, sensible order.
export function buildSteps(s) {
  const steps = [];
  const c = s.crop;
  if (num(c.left) || num(c.top) || num(c.right) || num(c.bottom)) {
    steps.push({ op: 'crop', left: num(c.left) / 100, top: num(c.top) / 100, right: 1 - num(c.right) / 100, bottom: 1 - num(c.bottom) / 100 });
  }
  if (num(s.rotate)) steps.push({ op: 'rotate', angle: num(s.rotate) });
  if (s.flipH) steps.push({ op: 'flip', direction: 'horizontal' });
  if (s.flipV) steps.push({ op: 'flip', direction: 'vertical' });
  if (s.size === 'resize') steps.push({ op: 'resize', max_side: num(s.resizeTo) });
  if (s.size === 'upscale') steps.push({ op: 'upscale', factor: num(s.upscale) });
  if (s.seamless) steps.push({ op: 'seamless', blend: num(s.blend) });
  const adjust = { brightness: num(s.brightness), contrast: num(s.contrast), saturation: num(s.saturation), hue: num(s.hue) };
  if (Object.values(adjust).some(Boolean)) steps.push({ op: 'adjust', ...adjust });
  if (s.randomize) steps.push({ op: 'randomize', seed: num(s.seed), strength: num(s.strength) });
  return steps;
}

// Something to apply: steps, or a format conversion.
export function canApply(s) {
  return buildSteps(s).length > 0 || s.format !== 'auto';
}

export function resultText(preview, maxPx) {
  if (!preview || !preview.result_size) return '';
  const [sw, sh] = preview.source_size;
  const [w, h] = preview.result_size;
  let text = `${sw}×${sh} px → ${w}×${h} px`;
  if (preview.limited) text += ` (limited to ${maxPx || 'the maximum'} px)`;
  return text;
}

// Short label for the processing title shown in SketchUp's Undo menu.
export function undoTitle(s) {
  const names = { crop: 'Crop', rotate: 'Rotate', flip: 'Flip', resize: 'Resize', upscale: 'Upscale', seamless: 'Make Seamless', adjust: 'Adjust Colours', randomize: 'Randomize' };
  const ops = [...new Set(buildSteps(s).map((st) => names[st.op]))];
  if (!ops.length) return 'Convert Texture';
  return ops.length > 2 ? 'Process Texture' : ops.join(' + ');
}
