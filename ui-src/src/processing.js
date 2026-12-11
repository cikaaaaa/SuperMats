// Pure helpers for the processing sheet (unit-tested with node:test).

export const SIZE_CHOICES = [1024, 2048, 4096, 8192];

export function defaultProcessState() {
  return {
    size: 'keep', // keep | resize | upscale
    resizeTo: 2048,
    upscale: 2,
    upscaleQuality: 'auto', // auto (best available) | ai | basic
    sharpenDetails: false, // sharpen and bring out detail after upscaling
    sharpenAmount: 50,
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
    seamlessMode: 'smart', // smart | organic | blend
    lighting: 60, // even out light and colour drifts (smart seamless, no-repeat)
    spots: 0, // tone down stand-out marks
    offsetX: 0, // move the join, % of the image
    offsetY: 0,
    noRepeat: false, // bigger texture made of rearranged pieces
    noRepeatFactor: 2,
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
  if (s.size === 'upscale') {
    const step = { op: 'upscale', factor: num(s.upscale), quality: s.upscaleQuality || 'auto' };
    if (s.sharpenDetails && num(s.sharpenAmount) > 0) step.enhance = num(s.sharpenAmount);
    steps.push(step);
  }
  if (s.noRepeat) {
    // Built from pieces and joined like Smart seamless, so it tiles by itself.
    steps.push({ op: 'norepeat', factor: num(s.noRepeatFactor) || 2, seed: num(s.seed) || 1, lighting: num(s.lighting), spots: num(s.spots) });
  } else if (s.seamless) {
    const mode = s.seamlessMode || 'smart';
    const step = { op: 'seamless', blend: num(s.blend), mode, seed: num(s.seed) || 1 };
    if (mode === 'smart') Object.assign(step, { lighting: num(s.lighting), spots: num(s.spots), offset_x: num(s.offsetX) / 100, offset_y: num(s.offsetY) / 100 });
    steps.push(step);
  }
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
  const names = { crop: 'Crop', rotate: 'Rotate', flip: 'Flip', resize: 'Resize', upscale: 'Upscale', seamless: 'Make Seamless', norepeat: 'Avoid Repeats', adjust: 'Adjust Colours', randomize: 'Randomize' };
  const ops = [...new Set(buildSteps(s).map((st) => names[st.op]))];
  if (!ops.length) return 'Convert Texture';
  return ops.length > 2 ? 'Process Texture' : ops.join(' + ');
}

// ----- PBR maps sheet -----

export const PBR_MAP_CHOICES = [['normal', 'Normal'], ['roughness', 'Roughness'], ['ao', 'Ambient occlusion']];

export function defaultPbrState() {
  return {
    maps: { normal: true, roughness: true, ao: true },
    normal_strength: 3,
    detail: 50,
    invert_height: false,
    roughness_base: 70, // percent in the panel, 0..1 for the engine
    roughness_variation: 30,
    invert_roughness: false,
    ao_strength: 50,
    metallic: 0,
  };
}

export function pbrRequest(s) {
  return {
    maps: Object.entries(s.maps).filter(([, on]) => on).map(([k]) => k),
    params: {
      normal_strength: Number(s.normal_strength),
      detail: Number(s.detail),
      invert_height: Boolean(s.invert_height),
      roughness_base: Number(s.roughness_base) / 100,
      roughness_variation: Number(s.roughness_variation) / 100,
      invert_roughness: Boolean(s.invert_roughness),
      ao_strength: Number(s.ao_strength) / 100,
    },
    metallic: Number(s.metallic) / 100,
  };
}

export function progressText(fraction, message) {
  const pct = Math.round((Number(fraction) || 0) * 100);
  return message ? `${pct}% · ${message}` : `${pct}%`;
}

// ----- Crop box -----

export const MIN_CROP_SIZE = 5; // percent of the image that must remain each way

// Moves or resizes the crop (percent cut from each edge) by a drag of
// (dx, dy) percent. handle: "move" or a corner "nw" | "ne" | "sw" | "se".
export function dragCrop(crop, handle, dx, dy) {
  const c = { ...crop };
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
  if (handle === 'move') {
    const mx = clamp(dx, -c.left, c.right);
    const my = clamp(dy, -c.top, c.bottom);
    return { left: c.left + mx, right: c.right - mx, top: c.top + my, bottom: c.bottom - my };
  }
  if (handle.includes('w')) c.left = clamp(c.left + dx, 0, 100 - c.right - MIN_CROP_SIZE);
  if (handle.includes('e')) c.right = clamp(c.right - dx, 0, 100 - c.left - MIN_CROP_SIZE);
  if (handle.includes('n')) c.top = clamp(c.top + dy, 0, 100 - c.bottom - MIN_CROP_SIZE);
  if (handle.includes('s')) c.bottom = clamp(c.bottom - dy, 0, 100 - c.top - MIN_CROP_SIZE);
  return c;
}

export function roundCrop(crop) {
  return Object.fromEntries(Object.entries(crop).map(([k, v]) => [k, Math.round(v * 10) / 10]));
}

// ----- Where each map goes -----

export const RENDERERS = [
  ['sketchup', 'SketchUp 2025+'],
  ['vray', 'V-Ray'],
  ['enscape', 'Enscape'],
  ['d5', 'D5 Render'],
  ['twinmotion', 'Twinmotion / Unreal'],
];

// What each map is and which slot it goes in, per renderer. SketchUp's own
// slots are filled by "Apply to material"; the others matter when the
// exported maps are used in a renderer.
export const MAP_TIPS = {
  color: {
    title: 'Colour (base colour)',
    what: 'The visible colour of the surface, without light or shadow baked in.',
    slots: { sketchup: 'Material texture (already set)', vray: 'Diffuse', enscape: 'Albedo', d5: 'Base Color', twinmotion: 'Base color' },
  },
  normal: {
    title: 'Normal',
    what: 'Fakes small bumps and grooves so light catches the relief. OpenGL style (green = up).',
    slots: {
      sketchup: 'Normal map (added by Apply)',
      vray: 'Bump slot, set to Normal map (OpenGL)',
      enscape: 'Bump: Normal map',
      d5: 'Normal (if bumps look inverted, flip Y)',
      twinmotion: 'Normal (Unreal expects DirectX: flip the green channel)',
    },
  },
  roughness: {
    title: 'Roughness',
    what: 'Where the surface is matte (white) or shiny (black).',
    slots: {
      sketchup: 'Roughness (added by Apply)',
      vray: 'Reflection: Roughness (tick "Use roughness"), or invert it for Glossiness',
      enscape: 'Roughness',
      d5: 'Roughness',
      twinmotion: 'Roughness',
    },
  },
  ao: {
    title: 'Ambient occlusion',
    what: 'Darkens cracks and gaps that light hardly reaches.',
    slots: {
      sketchup: 'Ambient occlusion (added by Apply)',
      vray: 'Usually not needed (V-Ray calculates it); can be multiplied into Diffuse',
      enscape: 'Not used (calculated live)',
      d5: 'AO',
      twinmotion: 'Ambient occlusion',
    },
  },
  height: {
    title: 'Height (export only)',
    what: 'Real depth for displacement: the surface is actually pushed in and out.',
    slots: {
      sketchup: 'Not used by SketchUp',
      vray: 'Displacement (modifier or material slot)',
      enscape: 'Displacement (Height map)',
      d5: 'Displacement / Height',
      twinmotion: 'Height / Displacement',
    },
  },
  metallic: {
    title: 'Metallic',
    what: 'Metal (1) or not (0). Most materials are 0; set with the Metallic slider.',
    slots: { sketchup: 'Metallic (added by Apply)', vray: 'Metalness', enscape: 'Metallic', d5: 'Metallic', twinmotion: 'Metallic' },
  },
};

export function mapTip(kind, renderer) {
  const tip = MAP_TIPS[kind];
  if (!tip) return null;
  const where = tip.slots[renderer] || tip.slots.sketchup;
  return { title: tip.title, what: tip.what, where };
}
