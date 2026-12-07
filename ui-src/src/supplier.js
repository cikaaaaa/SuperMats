// Supplier import: pure helpers (no DOM), shared by the sheet and the tests.

export const DEFAULT_SWATCH_WIDTH_MM = 600; // catalogue swatches don't say their real size
export const MIN_BOX_PX = 8;
export const SMALL_PICTURE_PX = 1024; // smaller pictures are offered Local AI 4x

export function pixelsText(w, h) {
  return `${w} × ${h} px`;
}

// "1220 × 2440 px, 1.22 m wide" for a picture with a known real width.
export function pictureText(pic) {
  const parts = [pixelsText(pic.width, pic.height)];
  if (pic.width_mm) parts.push(pic.width_mm >= 1000 ? `${(pic.width_mm / 1000).toFixed(2).replace(/\.?0+$/, '')} m wide` : `${Math.round(pic.width_mm)} mm wide`);
  return parts.join(', ');
}

export function sizesText(sizes) {
  return (sizes || []).map(([a, b]) => `${Math.round(a)} × ${Math.round(b)} mm`).join(', ');
}

export function materialName(code, name, fallback = 'Supplier material') {
  return [code, name].filter(Boolean).join(' ').trim() || fallback;
}

// Tags kept with a library material: supplier, code and finish, lower case.
export function supplierTags({ supplier, code, finish } = {}) {
  return [supplier, code, finish].filter(Boolean).map((t) => String(t).toLowerCase().slice(0, 40)).join(', ');
}

export function fileStem(path) {
  return String(path || '').split(/[\\/]/).pop().replace(/\.[^.]+$/, '');
}

// Moves or resizes a box [x, y, w, h] (image pixels) by a drag of (dx, dy)
// pixels. handle: "move" or a corner "nw" | "ne" | "sw" | "se". The box
// stays inside the image and never gets smaller than MIN_BOX_PX.
export function dragBox(box, handle, dx, dy, imgW, imgH) {
  let [x, y, w, h] = box;
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
  if (handle === 'move') {
    return [clamp(x + dx, 0, imgW - w), clamp(y + dy, 0, imgH - h), w, h];
  }
  let x1 = x + w;
  let y1 = y + h;
  if (handle.includes('w')) x = clamp(x + dx, 0, x1 - MIN_BOX_PX);
  if (handle.includes('e')) x1 = clamp(x1 + dx, x + MIN_BOX_PX, imgW);
  if (handle.includes('n')) y = clamp(y + dy, 0, y1 - MIN_BOX_PX);
  if (handle.includes('s')) y1 = clamp(y1 + dy, y + MIN_BOX_PX, imgH);
  return [x, y, x1 - x, y1 - y];
}

// A box drawn by dragging from (x0, y0) to (x1, y1), in either direction.
export function boxFromDrag(x0, y0, x1, y1, imgW, imgH) {
  const clamp = (v, hi) => Math.min(hi, Math.max(0, v));
  const ax = clamp(Math.min(x0, x1), imgW);
  const ay = clamp(Math.min(y0, y1), imgH);
  const bx = clamp(Math.max(x0, x1), imgW);
  const by = clamp(Math.max(y0, y1), imgH);
  if (bx - ax < MIN_BOX_PX || by - ay < MIN_BOX_PX) return null;
  return [Math.round(ax), Math.round(ay), Math.round(bx - ax), Math.round(by - ay)];
}

// The four corners of a box, for straightening: TL, TR, BR, BL.
export function cornersOf([x, y, w, h]) {
  return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];
}

export function moveCorner(corners, index, dx, dy, imgW, imgH) {
  const clamp = (v, hi) => Math.min(hi, Math.max(0, v));
  return corners.map((p, i) => (i === index ? [clamp(p[0] + dx, imgW), clamp(p[1] + dy, imgH)] : p));
}

export function roundBox(box) {
  return box.map((v) => Math.round(v));
}

// Should a picture of this size be enlarged by default?
export function defaultEnlarge(w, h, aiAvailable) {
  if (Math.max(w, h) >= SMALL_PICTURE_PX) return 'none';
  return aiAvailable ? 'ai' : 'basic';
}

// One entry of the review list, from a product page's best picture.
export function reviewFromProduct(page) {
  const pic = (page.pictures || [])[0];
  if (!page.ok || !pic) return null;
  return {
    src: pic.path,
    preview: pic.preview,
    name: materialName(page.code, page.name),
    width_mm: Math.round(pic.width_mm || DEFAULT_SWATCH_WIDTH_MM),
    width_known: Boolean(pic.width_mm),
    tags: supplierTags(page),
    source: page.supplier || 'supplier',
    pixels: [pic.width, pic.height],
    include: true,
  };
}

// Payload for generate:create from a review entry ("From my picture").
export function createRequest(item, opts) {
  return {
    kind: 'image',
    src: item.src,
    name: String(item.name || '').trim() || 'Supplier material',
    width_mm: Number(item.width_mm) || DEFAULT_SWATCH_WIDTH_MM,
    params: { width_mm: Number(item.width_mm) || DEFAULT_SWATCH_WIDTH_MM, seed: 1 },
    size: Math.max(...(item.pixels || [2048])) >= 3000 ? 4096 : 2048,
    to_model: Boolean(opts.to_model),
    to_library: Boolean(opts.to_library),
    category: opts.category || '',
    tags: item.tags || '',
    source: item.source || 'supplier',
  };
}
