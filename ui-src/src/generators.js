// Settings for each kind of new material (pure data and helpers, unit-tested).
// Field types: range [min, max, step, suffix], color, select [[value, label]].

const range = (key, label, min, max, value, step = 1, suffix = '') => ({ key, label, type: 'range', min, max, step, value, suffix });
const color = (key, label, value) => ({ key, label, type: 'color', value });
const select = (key, label, options, value) => ({ key, label, type: 'select', options, value });

export const MATERIAL_KINDS = [
  { kind: 'tiles', label: 'Tiles', width: 1200, fields: [
    range('columns', 'Tiles across', 1, 20, 4), range('rows', 'Tiles down', 1, 20, 4),
    select('layout', 'Layout', [['grid', 'Grid'], ['staggered', 'Staggered']], 'grid'),
    range('joint', 'Joint width', 0, 15, 2, 0.5, '%'), range('bevel', 'Edge bevel', 0, 100, 30, 1, '%'),
    range('variation', 'Tone variation', 0, 100, 20, 1, '%'), range('gloss', 'Gloss', 0, 100, 60, 1, '%'),
    color('color', 'Tile colour', '#e8e4dc'), color('joint_color', 'Joint colour', '#9a948a')] },
  { kind: 'brick', label: 'Brick', width: 900, fields: [
    range('columns', 'Bricks across', 1, 12, 4), range('rows', 'Courses down', 2, 40, 10),
    range('joint', 'Mortar width', 0, 30, 12, 1, '%'), range('variation', 'Colour mix', 0, 100, 50, 1, '%'),
    color('color', 'Brick colour', '#9c4a32'), color('color2', 'Second colour', '#7a3a28'), color('joint_color', 'Mortar colour', '#b8b0a2')] },
  { kind: 'planks', label: 'Wood planks', width: 1000, fields: [
    range('planks', 'Planks across', 1, 16, 5), range('segments', 'Joints along', 1, 6, 2),
    range('gap', 'Gap', 0, 5, 0.8, 0.1, '%'), range('grain', 'Grain density', 0, 100, 50, 1, '%'),
    range('variation', 'Board variation', 0, 100, 40, 1, '%'), range('gloss', 'Gloss', 0, 100, 30, 1, '%'),
    color('color', 'Light wood', '#c39a6b'), color('color2', 'Dark wood', '#8a5a34')] },
  { kind: 'concrete', label: 'Concrete', width: 2000, fields: [
    range('variation', 'Blotches', 0, 100, 40, 1, '%'), range('pores', 'Pores', 0, 100, 30, 1, '%'),
    color('color', 'Colour', '#9a9792')] },
  { kind: 'stone', label: 'Stone paving', width: 1500, fields: [
    range('stones', 'Stones across', 2, 16, 5), range('joint', 'Joint width', 0, 25, 6, 1, '%'),
    range('variation', 'Colour mix', 0, 100, 60, 1, '%'),
    color('color', 'Stone colour', '#a39a8a'), color('color2', 'Second colour', '#6f675c'), color('joint_color', 'Joint colour', '#5d5850')] },
  { kind: 'terrazzo', label: 'Terrazzo', width: 800, fields: [
    range('density', 'Chips', 5, 100, 40, 1, '%'), range('chip_size', 'Chip size', 5, 100, 30, 1, '%'),
    range('gloss', 'Gloss', 0, 100, 60, 1, '%'), color('color', 'Base colour', '#e9e4da')] },
  { kind: 'marble', label: 'Marble', width: 1200, fields: [
    range('veins', 'Veins', 1, 10, 3), range('turbulence', 'Swirl', 0, 100, 70, 1, '%'),
    range('sharpness', 'Vein sharpness', 0, 100, 50, 1, '%'), range('gloss', 'Polish', 0, 100, 80, 1, '%'),
    color('color', 'Stone colour', '#eeebe5'), color('color2', 'Vein colour', '#6b6660')] },
  { kind: 'image', label: 'From my picture', width: 1000, fields: [] },
  { kind: 'color', label: 'Plain colour', width: 0, fields: [color('color', 'Colour', '#9caf88')] },
];

export function kindInfo(kind) {
  return MATERIAL_KINDS.find((k) => k.kind === kind) || MATERIAL_KINDS[0];
}

export function defaultGeneratorState(kind = 'tiles') {
  const info = kindInfo(kind);
  return {
    kind: info.kind,
    params: Object.fromEntries(info.fields.map((f) => [f.key, f.value])),
    seed: 1,
    name: info.kind === 'image' ? '' : info.label,
    width_mm: info.width,
    size: 2048,
    src: null,
    to_model: true,
    to_library: false,
    category: '',
  };
}

// Message payload for generate:preview / generate:create.
export function generatorRequest(s) {
  const params = { ...s.params, seed: s.seed };
  if (s.kind === 'image') params.width_mm = Number(s.width_mm) || 1000;
  const req = { kind: s.kind, params, name: String(s.name || '').trim(), width_mm: Number(s.width_mm) || 0,
    size: Number(s.size) || 2048, to_model: Boolean(s.to_model), to_library: Boolean(s.to_library), category: s.category || '' };
  if (s.kind === 'image') req.src = s.src;
  if (s.tags) req.tags = s.tags;
  if (s.source) req.source = s.source;
  return req;
}

export function canCreate(s) {
  if (!String(s.name || '').trim()) return false;
  if (!s.to_model && !s.to_library) return false;
  if (s.kind === 'image' && !s.src) return false;
  return true;
}

export function realSizeText(widthMm) {
  const mm = Number(widthMm) || 0;
  if (!mm) return '';
  return mm >= 1000 ? `${(mm / 1000).toFixed(mm % 1000 ? 2 : 0)} m wide` : `${Math.round(mm)} mm wide`;
}
