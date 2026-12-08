// Pure helpers for the Grout… sheet (no DOM), so they can be tested.

export const PATTERNS = [
  ['stack', 'Stack (grid)'],
  ['half', '½ offset (brick)'],
  ['third', '⅓ offset'],
  ['planks', 'Planks, random lengths'],
  ['herringbone', 'Herringbone'],
  ['chevron', 'Chevron'],
];

export const ORIGINS = [
  ['corner', 'Bottom-left corner of each face'],
  ['centre', 'Centre of each face'],
  ['point', 'A point I click in the model'],
];

export const PLANK_PATTERNS = new Set(['planks', 'herringbone', 'chevron']);

const clamp = (v, lo, hi, fallback) => {
  const n = Number(v);
  return Number.isFinite(n) ? Math.min(hi, Math.max(lo, n)) : fallback;
};

// Tile size (mm) of grout found in the picture, rounded to 5 mm, or null.
export function foundTileMm(detected) {
  if (!detected?.found || !detected.width || !detected.width_mm) return null;
  const mmPerPx = detected.width_mm / detected.width;
  const [w, h] = detected.tile_px || [];
  if (!w || !h) return null;
  const round = (v) => Math.max(5, Math.round((v * mmPerPx) / 5) * 5);
  return [round(w), round(h)];
}

export function detectText(detected) {
  if (!detected) return 'Looking for grout in the texture…';
  if (!detected.found) return 'No grout lines found in this texture. It will be used as the tile surface as it is.';
  const n = detected.tiles?.length || 0;
  const mm = foundTileMm(detected);
  return `Found grout lines: ${n} tile${n === 1 ? '' : 's'}${mm ? `, about ${mm[0]} × ${mm[1]} mm each` : ''}.`;
}

export function defaultGroutState(detected, saved) {
  const found = foundTileMm(detected);
  const s = {
    tile_w: found ? found[0] : 600,
    tile_h: found ? found[1] : 600,
    joint: 2,
    grout_color: '#b9b4aa',
    pattern: 'stack',
    variation: 30,
    seed: 1,
    bevel: 0.8,
    remove_grout: Boolean(detected?.found),
    manual: { cols: 0, rows: 0 },
    origin: 'corner',
    lines: false,
    grout_png: false,
    to_library: false,
    category: 'Tiles',
    new_name: '',
  };
  if (saved?.params) {
    const p = saved.params;
    ['tile_w', 'tile_h', 'joint', 'grout_color', 'pattern', 'variation', 'seed', 'bevel'].forEach((k) => { if (p[k] !== undefined) s[k] = p[k]; });
    s.remove_grout = Boolean(p.remove_grout);
    if (p.manual) s.manual = { cols: Number(p.manual.cols) || 0, rows: Number(p.manual.rows) || 0 };
    if (saved.origin) s.origin = saved.origin;
  }
  return s;
}

export function groutParams(s) {
  const params = {
    tile_w: clamp(s.tile_w, 10, 5000, 600),
    tile_h: clamp(s.tile_h, 10, 5000, 600),
    joint: clamp(s.joint, 0, 50, 2),
    grout_color: /^#[0-9a-f]{6}$/i.test(s.grout_color) ? s.grout_color : '#b9b4aa',
    pattern: PATTERNS.some(([v]) => v === s.pattern) ? s.pattern : 'stack',
    variation: clamp(s.variation, 0, 100, 30),
    seed: Math.round(clamp(s.seed, 0, 2 ** 31 - 1, 1)),
    bevel: clamp(s.bevel, 0, 10, 0.8),
    remove_grout: Boolean(s.remove_grout),
  };
  const cols = Math.round(clamp(s.manual?.cols, 0, 50, 0));
  const rows = Math.round(clamp(s.manual?.rows, 0, 50, 0));
  if (cols || rows) params.manual = { cols, rows };
  return params;
}

// Problems that stop Apply, in words; null when fine.
export function groutProblem(s, { picked = false } = {}) {
  const w = Number(s.tile_w);
  const h = Number(s.tile_h);
  if (!(w >= 10 && w <= 5000) || !(h >= 10 && h <= 5000)) return 'Tile sizes must be between 10 and 5000 mm.';
  const j = Number(s.joint);
  if (!(j >= 0 && j <= 50)) return 'The joint must be between 0 and 50 mm.';
  if (!String(s.new_name || '').trim()) return 'Give the new material a name.';
  if (s.origin === 'point' && !picked) return 'Click "Pick in model" to choose the start point.';
  return null;
}

const fmt = (v) => `${Math.round(Number(v) * 10) / 10}`;

export function groutName(name, s) {
  const pattern = s.pattern === 'stack' ? '' : ` ${s.pattern}`;
  return `${name} ${fmt(s.tile_w)}x${fmt(s.tile_h)}${pattern}`;
}

export function sizeLabels(pattern) {
  return PLANK_PATTERNS.has(pattern) ? ['Plank length', 'Plank width'] : ['Tile width', 'Tile height'];
}

export function moduleText(preview) {
  if (!preview?.width_mm) return '';
  return `One repeat: ${Math.round(preview.width_mm)} × ${Math.round(preview.height_mm)} mm, ${preview.tiles} tile${preview.tiles === 1 ? '' : 's'}.`;
}
