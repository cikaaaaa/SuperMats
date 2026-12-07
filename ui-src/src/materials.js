// Pure helpers for the Materials tab (unit-tested with node:test).

export function filterAndSort(items, query = '', sort = 'name') {
  const q = query.trim().toLowerCase();
  const list = q
    ? items.filter((i) => i.name.toLowerCase().includes(q) || (i.texture?.file || '').toLowerCase().includes(q))
    : [...items];
  const byName = (a, b) => a.name.localeCompare(b.name, undefined, { sensitivity: 'base', numeric: true });
  switch (sort) {
    case 'uses':
      return list.sort((a, b) => b.uses - a.uses || byName(a, b));
    case 'unused':
      return list.sort((a, b) => (a.uses === 0 ? 0 : 1) - (b.uses === 0 ? 0 : 1) || byName(a, b));
    case 'size':
      return list.sort((a, b) => pixels(b) - pixels(a) || byName(a, b));
    default:
      return list.sort(byName);
  }
}

function pixels(item) {
  return item.texture ? item.texture.px[0] * item.texture.px[1] : 0;
}

export function usageText(uses) {
  if (uses === 0) return 'Not used';
  return uses === 1 ? 'Used once' : `Used ${uses}×`;
}

export function textureText(texture) {
  if (!texture) return 'Colour only';
  const [w, h] = texture.px;
  return `${texture.file} · ${w}×${h} px · ${texture.size_text}`;
}

export function summary(items) {
  const unused = items.filter((i) => i.uses === 0).length;
  const textured = items.filter((i) => i.textured).length;
  return `${items.length} materials · ${textured} textured · ${unused} unused`;
}

export function duplicateText(groups) {
  if (!groups.length) return '';
  const extra = groups.reduce((n, g) => n + g.length - 1, 0);
  return `${extra} duplicate material${extra === 1 ? '' : 's'} found in ${groups.length} group${groups.length === 1 ? '' : 's'}`;
}

// Materials used by the SketchUp selection come first (in selection
// order); with only=true the list shows just those.
export function withPicked(items, picked = [], only = false) {
  if (!picked.length) return items;
  const rank = new Map(picked.map((name, i) => [name, i]));
  const hits = items.filter((i) => rank.has(i.name)).sort((a, b) => rank.get(a.name) - rank.get(b.name));
  return only ? hits : [...hits, ...items.filter((i) => !rank.has(i.name))];
}

export function pickedText(count, source) {
  if (source === 'current') return 'Picked in SketchUp';
  return `In your selection: ${count} material${count === 1 ? '' : 's'}`;
}
