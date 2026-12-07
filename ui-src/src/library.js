// Pure helpers for the Library tab (unit-tested with node:test).

export function librarySizeText(item) {
  const parts = [];
  if (item.px_w) parts.push(`${item.px_w}×${item.px_h} px`);
  if (item.width_mm) {
    const fmt = (mm) => (mm >= 1000 ? `${trim(mm / 1000)} m` : `${trim(mm)} mm`);
    parts.push(item.height_mm ? `${fmt(item.width_mm)} × ${fmt(item.height_mm)}` : fmt(item.width_mm));
  }
  return parts.join(' · ') || 'Colour only';
}

function trim(value) {
  return String(Math.round(value * 10) / 10);
}

export function tagsText(tags) {
  return (tags || []).join(', ');
}

export function libraryCountText(shown, total) {
  if (total === 0) return '';
  if (shown === total) return `${total} material${total === 1 ? '' : 's'}`;
  return `${shown} of ${total} materials`;
}
