import { on, send } from './bridge.js';
import { $, button, el, openSheet } from './dom.js';
import { openGenerator, setQuietCreates } from './generator-view.js';
import { progressText } from './processing.js';
import {
  boxFromDrag, cornersOf, createRequest, defaultEnlarge, DEFAULT_SWATCH_WIDTH_MM, dragBox, fileStem,
  materialName, moveCorner, pictureText, pixelsText, reviewFromProduct, roundBox, sizesText, supplierTags,
} from './supplier.js';

// "Import from supplier" sheet: a supplier's web page, a PDF catalogue or a
// picture (screenshot, scan, photo). Pick a material picture, adjust the box,
// then it opens in New material (or, for many at once, a review list).
let current = null;
let aiAvailable = false;
let reqCounter = 0;

const SOURCES = [
  ['web', 'Web page'],
  ['pdf', 'PDF catalogue'],
  ['image', 'Picture or screenshot'],
];

function fresh(source = 'web') {
  return { source, url: '', page: null, pdf: null, scan: null, selected: -1, enlarge: 'ai', review: null,
    ticked: new Set(), opts: { to_model: true, to_library: true, category: '' } };
}

// ---------------------------------------------------------------- render

function render() {
  if (!current) return;
  const s = current.state;
  current.sheet.body.replaceChildren(
    el('div', { class: 'sm-kinds', role: 'radiogroup', 'aria-label': 'Where from' },
      SOURCES.map(([key, label]) => el('button', {
        type: 'button', role: 'radio', class: `sm-kind${s.source === key ? ' is-active' : ''}`,
        'aria-checked': String(s.source === key), onclick: () => { current.state = fresh(key); render(); },
      }, label))),
    s.review ? reviewView() : s.source === 'web' ? webView() : s.source === 'pdf' ? pdfView() : imageView(),
    el('div', { class: 'sm-job', id: 'sup-job', hidden: !current.running, 'aria-live': 'polite' },
      el('progress', { max: 1, value: current.progress?.fraction || 0 }),
      el('span', { class: 'sm-small' }, current.progress ? progressText(current.progress.fraction, current.progress.message) : 'Working…'),
      button('Cancel', () => send('supplier:cancel'), { class: 'sm-button sm-button--small' })),
    current.error ? el('p', { class: 'sm-error', role: 'alert' }, current.error) : '');
}

// ----- web page

function webView() {
  const s = current.state;
  const read = () => {
    if (!s.url.trim()) return;
    s.page = null;
    s.ticked = new Set();
    send('supplier:web', { url: s.url.trim() });
  };
  return el('div', { class: 'sm-sup' },
    el('form', { class: 'sm-row', onsubmit: (e) => { e.preventDefault(); read(); } },
      el('input', { type: 'url', class: 'sm-grow', placeholder: 'Paste a product or product-list page address', value: s.url,
        'aria-label': 'Supplier page address', oninput: (e) => { s.url = e.target.value; } }),
      el('button', { type: 'submit', class: 'sm-button sm-button--primary', disabled: current.running }, 'Read page')),
    el('p', { class: 'sm-small sm-muted' }, 'Only this page is read, like opening it in a browser. A list page shows its products; a product page shows its pictures and sizes.'),
    s.page?.kind === 'list' ? listView(s.page) : '',
    s.page?.kind === 'product' ? productView(s.page) : '');
}

function listView(page) {
  const s = current.state;
  const count = () => `${s.ticked.size} ticked`;
  return el('div', { class: 'sm-sup' },
    el('p', { class: 'sm-small' }, `${page.products.length} products or collections on this page${page.title ? ` (${page.title})` : ''}. Tick the products you want, or Open a collection to see what's in it.`),
    el('div', { class: 'sm-row sm-row--wrap' },
      button('Tick all', () => { page.products.forEach((p) => s.ticked.add(p.link)); render(); }, { class: 'sm-button sm-button--small' }),
      button('Untick all', () => { s.ticked.clear(); render(); }, { class: 'sm-button sm-button--small' })),
    el('div', { class: 'sm-sup-grid' }, page.products.map((p) => el('label', { class: `sm-sup-card${s.ticked.has(p.link) ? ' is-active' : ''}` },
      el('input', { type: 'checkbox', checked: s.ticked.has(p.link), onchange: (e) => {
        if (e.target.checked) s.ticked.add(p.link); else s.ticked.delete(p.link);
        e.target.closest('.sm-sup-card').classList.toggle('is-active', e.target.checked);
        $('#sup-get').textContent = `Get ${count()}`;
        $('#sup-get').disabled = !s.ticked.size;
      } }),
      p.preview ? el('img', { src: p.preview, alt: '' }) : el('div', { class: 'sm-sup-noimg' }),
      el('span', { class: 'sm-small' }, materialName(p.code, p.title, 'Product')),
      el('button', { type: 'button', class: 'sm-link sm-small', title: 'Open this product or collection on its own',
        onclick: (e) => { e.preventDefault(); s.url = p.link; s.page = null; send('supplier:web', { url: p.link }); } }, 'Open')))),
    el('div', { class: 'sm-row sm-sheet-actions' },
      button(`Get ${count()}`, () => send('supplier:web_many', { links: [...s.ticked] }),
        { id: 'sup-get', class: 'sm-button sm-button--primary', disabled: !s.ticked.size || current.running }),
      el('span', { class: 'sm-small sm-muted' }, 'Each product page is opened for its full-size picture and size.')));
}

function productView(page) {
  const s = current.state;
  if (s.selected < 0) s.selected = 0;
  const pic = page.pictures[s.selected];
  const facts = [
    page.sizes_mm?.length ? `Sizes: ${sizesText(page.sizes_mm)}` : '',
    page.thickness_mm ? `Thickness: ${page.thickness_mm} mm` : '',
    page.finish ? `Finish: ${page.finish}` : '',
  ].filter(Boolean);
  return el('div', { class: 'sm-sup' },
    el('p', {}, el('strong', {}, materialName(page.code, page.name, 'Product')), ` · ${page.supplier}`),
    facts.length ? el('p', { class: 'sm-small' }, facts.join(' · ')) : '',
    el('p', { class: 'sm-small sm-muted' }, 'Choose the picture of the material itself (not a room photo). The biggest is first.'),
    el('div', { class: 'sm-sup-grid' }, page.pictures.map((p, i) => el('button', {
      type: 'button', class: `sm-sup-card${i === s.selected ? ' is-active' : ''}`, 'aria-pressed': String(i === s.selected),
      onclick: () => { s.selected = i; render(); },
    }, el('img', { src: p.preview, alt: '' }), el('span', { class: 'sm-small' }, pictureText(p))))),
    el('div', { class: 'sm-row sm-sheet-actions' },
      button('Use this picture', () => useWebPicture(page, pic), { class: 'sm-button sm-button--primary', disabled: !pic })));
}

function useWebPicture(page, pic) {
  const preset = {
    src: pic.path,
    name: materialName(page.code, page.name, fileStem(pic.path)),
    width_mm: Math.round(pic.width_mm || DEFAULT_SWATCH_WIDTH_MM),
    size: Math.max(pic.width, pic.height) >= 3000 ? 4096 : 2048,
    tags: supplierTags(page),
    source: page.supplier,
    to_library: true,
  };
  close();
  openGenerator('image', preset);
}

// ----- PDF catalogue

function pdfView() {
  const s = current.state;
  if (s.scan) return scanView();
  return el('div', { class: 'sm-sup' },
    el('div', { class: 'sm-row sm-row--wrap' },
      button(s.pdf ? 'Open another PDF…' : 'Open PDF catalogue…', () => send('supplier:pick_pdf'), { class: 'sm-button sm-button--primary', disabled: current.running }),
      s.pdf ? el('span', { class: 'sm-small sm-muted' }, `${fileStem(s.pdf.src)}: ${s.pdf.pages} pages`) : ''),
    s.pdf ? el('p', { class: 'sm-small sm-muted' }, 'Choose a page with the materials you want.') : '',
    s.pdf ? el('div', { class: 'sm-sup-pages' }, s.pdf.thumbs.map((t, i) => el('button', {
      type: 'button', class: 'sm-sup-page', title: `Page ${i + 1}`,
      onclick: () => send('supplier:scan', { src: s.pdf.src, page: i }),
    }, el('img', { src: t, alt: `Page ${i + 1}` }), el('span', { class: 'sm-small' }, String(i + 1))))) : '');
}

// ----- picture or screenshot

function imageView() {
  const s = current.state;
  if (s.scan) return scanView();
  return el('div', { class: 'sm-sup' },
    button('Choose picture…', () => send('supplier:pick_image'), { class: 'sm-button sm-button--primary', disabled: current.running }),
    el('p', { class: 'sm-small sm-muted' }, 'A screenshot of a catalogue or website, a scan, or a photo of a sample. Swatches are found automatically; you can also draw a box, or set four corners to straighten a photo taken at an angle.'));
}

// ----- swatches on a page

function scanView() {
  const s = current.state;
  const scan = s.scan;
  const sw = scan.swatches[s.selected];
  const back = s.source === 'pdf' ? button('◀ Pages', () => { s.scan = null; s.selected = -1; render(); }, { class: 'sm-button sm-button--small' }) : '';
  const prevPage = s.source === 'pdf' && scan.page > 0 ? button('◀', () => send('supplier:scan', { src: scan.src, page: scan.page - 1 }), { class: 'sm-button sm-button--small', title: 'Previous page' }) : '';
  const nextPage = s.source === 'pdf' && s.pdf && scan.page < s.pdf.pages - 1 ? button('▶', () => send('supplier:scan', { src: scan.src, page: scan.page + 1 }), { class: 'sm-button sm-button--small', title: 'Next page' }) : '';
  return el('div', { class: 'sm-sup' },
    el('div', { class: 'sm-row sm-row--wrap' }, back, prevPage,
      el('span', { class: 'sm-small' }, s.source === 'pdf' ? `Page ${scan.page + 1}` : fileStem(scan.src)), nextPage,
      el('span', { class: 'sm-small sm-muted' }, `${scan.swatches.length} swatches found${scan.category ? ` · ${scan.category}` : ''}`)),
    scan.note ? el('p', { class: 'sm-small sm-muted' }, scan.note) : '',
    el('p', { class: 'sm-small sm-muted' }, 'Click a swatch to choose it; drag its corners to adjust. Drag on an empty part of the page to draw a new box. Tick several to create them all at once.'),
    pageCanvas(),
    sw ? swatchEditor(sw) : '',
    el('div', { class: 'sm-row sm-row--wrap sm-sheet-actions' },
      button('Use this swatch', () => extract([s.selected], true), { class: 'sm-button sm-button--primary', disabled: !sw || current.running }),
      button(`Create ticked (${s.ticked.size})`, () => extract([...s.ticked], false), { class: 'sm-button', disabled: !s.ticked.size || current.running })));
}

function swatchEditor(sw) {
  const s = current.state;
  const [, , w, h] = sw.box;
  return el('fieldset', { class: 'sm-fieldset' }, el('legend', {}, 'Chosen swatch'),
    el('label', { class: 'sm-field' }, el('span', {}, 'Name'),
      el('input', { type: 'text', maxlength: 80, value: sw.title || '', oninput: (e) => { sw.title = e.target.value; } })),
    el('p', { class: 'sm-small sm-muted' }, `${pixelsText(Math.round(w), Math.round(h))} on the page. Names are read from the page; check them.`),
    el('label', { class: 'sm-inline' }, el('input', { type: 'checkbox', checked: Boolean(sw.corners),
      onchange: (e) => { sw.corners = e.target.checked ? cornersOf(sw.box) : null; render(); } }),
    el('span', {}, 'Straighten (drag the 4 corners onto the sample\'s corners)')),
    el('label', { class: 'sm-inline' }, el('span', {}, 'Enlarge small pictures'),
      el('select', { onchange: (e) => { s.enlarge = e.target.value; } },
        [['ai', 'Local AI 4× (sharper)'], ['basic', 'Basic 4×'], ['none', 'Keep as is']]
          .map(([v, t]) => el('option', { value: v, selected: s.enlarge === v }, t)))));
}

// The page picture with a box per swatch. Boxes are in page pixels; the
// picture is shown smaller, so positions are scaled.
function pageCanvas() {
  const s = current.state;
  const scan = s.scan;
  const frame = el('div', { class: 'sm-sup-frame' }, el('img', { src: scan.preview, alt: 'Catalogue page', draggable: 'false' }));
  const pct = (v, total) => `${(100 * v) / total}%`;
  scan.swatches.forEach((sw, i) => {
    const [x, y, w, h] = sw.box;
    const active = i === s.selected;
    const box = el('div', {
      class: `sm-sup-box${active ? ' is-active' : ''}${sw.corners ? ' is-corners' : ''}`,
      style: `left:${pct(x, scan.width)};top:${pct(y, scan.height)};width:${pct(w, scan.width)};height:${pct(h, scan.height)}`,
      title: sw.title || `Swatch ${i + 1}`, 'data-index': i,
    },
    el('input', { type: 'checkbox', class: 'sm-sup-tick', checked: s.ticked.has(i), 'aria-label': `Tick ${sw.title || `swatch ${i + 1}`}`,
      onpointerdown: (e) => e.stopPropagation(),
      onchange: (e) => { if (e.target.checked) s.ticked.add(i); else s.ticked.delete(i); render(); } }),
    active && !sw.corners ? ['nw', 'ne', 'sw', 'se'].map((hd) => el('span', { class: `sm-sup-handle sm-sup-handle--${hd}`, 'data-handle': hd })) : '');
    box.addEventListener('pointerdown', (e) => {
      e.stopPropagation();
      if (!active) { s.selected = i; render(); return; }
      if (!sw.corners) startDrag(e, frame, (dx, dy) => { sw.box = roundBox(dragBox(sw.box, e.target.dataset.handle || 'move', dx, dy, scan.width, scan.height)); });
    });
    frame.append(box);
    if (active && sw.corners) {
      sw.corners.forEach((p, k) => {
        const dot = el('span', { class: 'sm-sup-corner', style: `left:${pct(p[0], scan.width)};top:${pct(p[1], scan.height)}`, title: ['Top left', 'Top right', 'Bottom right', 'Bottom left'][k] });
        dot.addEventListener('pointerdown', (e) => {
          e.stopPropagation();
          startDrag(e, frame, (dx, dy) => { sw.corners = moveCorner(sw.corners, k, dx, dy, scan.width, scan.height); });
        });
        frame.append(dot);
      });
    }
  });
  frame.addEventListener('pointerdown', (e) => drawBox(e, frame));
  return frame;
}

// Pointer drag in page pixels; apply(dx, dy) changes the state, then the
// sheet is redrawn once the drag ends (and live, cheaply, while dragging).
function startDrag(event, frame, apply) {
  event.preventDefault();
  const scan = current.state.scan;
  const rect = frame.getBoundingClientRect();
  const sx = scan.width / rect.width;
  const sy = scan.height / rect.height;
  let lastX = event.clientX;
  let lastY = event.clientY;
  const target = event.currentTarget;
  target.setPointerCapture?.(event.pointerId);
  const move = (e) => {
    apply((e.clientX - lastX) * sx, (e.clientY - lastY) * sy);
    lastX = e.clientX;
    lastY = e.clientY;
    requestRender();
  };
  const end = () => {
    target.removeEventListener('pointermove', move);
    target.removeEventListener('pointerup', end);
    target.removeEventListener('pointercancel', end);
    render();
  };
  target.addEventListener('pointermove', move);
  target.addEventListener('pointerup', end);
  target.addEventListener('pointercancel', end);
}

let renderQueued = false;
function requestRender() {
  if (renderQueued) return;
  renderQueued = true;
  requestAnimationFrame(() => { renderQueued = false; updateBoxes(); });
}

// Moves the active box and corners without rebuilding the sheet.
function updateBoxes() {
  const s = current?.state;
  const scan = s?.scan;
  if (!scan) return;
  const sw = scan.swatches[s.selected];
  const box = document.querySelector(`.sm-sup-box[data-index="${s.selected}"]`);
  if (!sw || !box) return;
  const pct = (v, total) => `${(100 * v) / total}%`;
  const [x, y, w, h] = sw.box;
  Object.assign(box.style, { left: pct(x, scan.width), top: pct(y, scan.height), width: pct(w, scan.width), height: pct(h, scan.height) });
  document.querySelectorAll('.sm-sup-corner').forEach((dot, k) => {
    if (!sw.corners) return;
    Object.assign(dot.style, { left: pct(sw.corners[k][0], scan.width), top: pct(sw.corners[k][1], scan.height) });
  });
}

function drawBox(event, frame) {
  if (event.button !== 0) return;
  event.preventDefault();
  const s = current.state;
  const scan = s.scan;
  const rect = frame.getBoundingClientRect();
  const toPage = (e) => [(e.clientX - rect.left) * (scan.width / rect.width), (e.clientY - rect.top) * (scan.height / rect.height)];
  const [x0, y0] = toPage(event);
  const ghost = el('div', { class: 'sm-sup-box is-active' });
  frame.append(ghost);
  frame.setPointerCapture?.(event.pointerId);
  let box = null;
  const move = (e) => {
    const [x1, y1] = toPage(e);
    box = boxFromDrag(x0, y0, x1, y1, scan.width, scan.height);
    if (box) Object.assign(ghost.style, { left: `${(100 * box[0]) / scan.width}%`, top: `${(100 * box[1]) / scan.height}%`, width: `${(100 * box[2]) / scan.width}%`, height: `${(100 * box[3]) / scan.height}%` });
  };
  const end = () => {
    frame.removeEventListener('pointermove', move);
    frame.removeEventListener('pointerup', end);
    if (box) {
      scan.swatches.push({ box, title: '', code: null, name: null, corners: null });
      s.selected = scan.swatches.length - 1;
    }
    render();
  };
  frame.addEventListener('pointermove', move);
  frame.addEventListener('pointerup', end);
}

// ----- cut out swatches

function swatchTags(sw) {
  const s = current.state;
  const supplier = s.source === 'pdf' && s.pdf ? fileStem(s.pdf.src) : null;
  return supplierTags({ supplier, code: sw.code });
}

function extract(indexes, single) {
  const s = current.state;
  const scan = s.scan;
  const items = indexes.map((i) => scan.swatches[i]).filter(Boolean);
  if (!items.length) return;
  current.pending = { single, total: items.length, done: [], queue: items.slice() };
  nextExtract();
}

function nextExtract() {
  const p = current.pending;
  const sw = p.queue.shift();
  if (!sw) { finishExtract(); return; }
  const scan = current.state.scan;
  const [, , w, h] = sw.box;
  // Big pictures are kept as they are; small ones are enlarged as chosen.
  const wanted = current.state.enlarge === 'ai' && !aiAvailable ? 'basic' : current.state.enlarge;
  const enlarge = defaultEnlarge(w, h, true) === 'none' ? 'none' : wanted;
  p.current = sw;
  p.req = ++reqCounter;
  send('supplier:extract', { page_src: scan.page_src, box: roundBox(sw.box), corners: sw.corners ? sw.corners.map(roundBox) : null, enlarge, req: p.req });
}

function onExtracted(result) {
  const p = current?.pending;
  if (!p || result.req !== p.req) return;
  const sw = p.current;
  p.done.push({
    src: result.path,
    preview: result.preview,
    name: sw.title || materialName(sw.code, sw.name, `Swatch ${p.done.length + 1}`),
    width_mm: DEFAULT_SWATCH_WIDTH_MM,
    width_known: false,
    tags: swatchTags(sw),
    source: current.state.source === 'pdf' ? 'catalogue' : 'picture',
    pixels: [result.width, result.height],
    include: true,
    category: current.state.scan.category || '',
  });
  nextExtract();
}

function finishExtract() {
  const p = current.pending;
  current.pending = null;
  if (p.single && p.done.length === 1) {
    const item = p.done[0];
    close();
    openGenerator('image', { src: item.src, name: item.name, width_mm: item.width_mm, tags: item.tags, source: item.source,
      category: item.category, to_library: true, size: Math.max(...item.pixels) >= 3000 ? 4096 : 2048 });
    return;
  }
  current.state.review = p.done;
  current.state.opts.category = p.done.find((d) => d.category)?.category || '';
  render();
}

// ----- review list: many materials at once

function reviewView() {
  const s = current.state;
  const items = s.review;
  const included = items.filter((i) => i.include);
  return el('div', { class: 'sm-sup' },
    el('div', { class: 'sm-row' },
      button('◀ Back', () => { s.review = null; render(); }, { class: 'sm-button sm-button--small' }),
      el('span', { class: 'sm-small' }, `${items.length} materials ready. Check the names and real widths.`)),
    el('div', { class: 'sm-sup-review' }, items.map((item) => el('div', { class: 'sm-sup-item' },
      el('input', { type: 'checkbox', checked: item.include, 'aria-label': 'Include', onchange: (e) => { item.include = e.target.checked; render(); } }),
      el('img', { src: item.preview, alt: '' }),
      el('div', { class: 'sm-grow' },
        el('input', { type: 'text', value: item.name, maxlength: 80, 'aria-label': 'Name', oninput: (e) => { item.name = e.target.value; } }),
        el('label', { class: 'sm-inline sm-small' }, el('span', {}, 'Real width (mm)'),
          el('input', { type: 'number', min: 10, max: 100000, step: 10, value: item.width_mm, class: 'sm-num', oninput: (e) => { item.width_mm = Number(e.target.value); } }),
          el('span', { class: 'sm-muted' }, item.width_known ? 'from the supplier' : 'please check'))),
    ))),
    el('label', { class: 'sm-inline' }, el('input', { type: 'checkbox', checked: s.opts.to_model, onchange: (e) => { s.opts.to_model = e.target.checked; render(); } }), el('span', {}, 'Add to this model')),
    el('label', { class: 'sm-inline' }, el('input', { type: 'checkbox', checked: s.opts.to_library, onchange: (e) => { s.opts.to_library = e.target.checked; render(); } }), el('span', {}, 'Save to my library')),
    s.opts.to_library ? el('label', { class: 'sm-field' }, el('span', {}, 'Library category'),
      el('input', { type: 'text', maxlength: 60, value: s.opts.category, placeholder: 'e.g. Laminates', oninput: (e) => { s.opts.category = e.target.value; } })) : '',
    el('div', { class: 'sm-row sm-sheet-actions' },
      button(`Create ${included.length} material${included.length === 1 ? '' : 's'}`, createAll,
        { class: 'sm-button sm-button--primary', disabled: !included.length || current.running || (!s.opts.to_model && !s.opts.to_library) })));
}

function createAll() {
  const s = current.state;
  current.creating = { queue: s.review.filter((i) => i.include), done: 0, failed: [] };
  setQuietCreates(true);
  current.running = true;
  render();
  nextCreate();
}

function nextCreate() {
  const c = current?.creating;
  if (!c) return;
  const item = c.queue.shift();
  if (!item) {
    setQuietCreates(false);
    current.creating = null;
    current.running = false;
    const msg = `Created ${c.done} material${c.done === 1 ? '' : 's'}${c.failed.length ? `; ${c.failed.length} failed: ${c.failed.join(', ')}` : ''}`;
    current.toast(msg, c.failed.length ? 'error' : 'ok');
    if (current.state.opts.to_library) current.onLibraryChanged?.();
    if (!c.failed.length) close(); else render();
    return;
  }
  c.item = item;
  current.progress = { fraction: c.done / (c.done + c.queue.length + 1), message: item.name };
  updateJob();
  send('generate:create', createRequest(item, current.state.opts));
}

function onGenerateJob({ state, message }) {
  const c = current?.creating;
  if (!c || state === 'running') return;
  if (state === 'done') c.done += 1; else c.failed.push(`${c.item.name} (${message})`);
  nextCreate();
}

// ---------------------------------------------------------------- wiring

function updateJob() {
  const job = $('#sup-job');
  if (!job) return;
  job.hidden = !current.running;
  const p = current.progress;
  job.querySelector('progress').value = p?.fraction || 0;
  job.querySelector('span').textContent = p ? progressText(p.fraction, p.message) : 'Working…';
}

function close() {
  current?.sheet.close();
}

export function openSupplier(source = 'web') {
  const sheet = openSheet('Import from supplier', () => { current = null; setQuietCreates(false); });
  current = { state: fresh(source), sheet, running: false, progress: null, error: null,
    toast: hooks.toast, onLibraryChanged: hooks.onLibraryChanged };
  render();
}

const hooks = { toast: () => {}, onLibraryChanged: null };

export function initSupplier(toast, onLibraryChanged) {
  hooks.toast = toast;
  hooks.onLibraryChanged = onLibraryChanged;
  on('ai:status', (status) => { aiAvailable = Boolean(status?.available); });
  on('supplier:job', ({ state, message }) => {
    if (!current) return;
    if (current.creating) return;
    current.running = state === 'running';
    current.error = state === 'error' ? message : null;
    if (state === 'running') current.progress = null;
    if (state === 'error' && current.pending) current.pending = null;
    if (state !== 'done') render();
  });
  on('supplier:progress', (p) => { if (current) { current.progress = p; updateJob(); } });
  on('supplier:web', (page) => {
    if (!current) return;
    current.state.page = page;
    current.state.selected = -1;
    render();
  });
  on('supplier:products', ({ products }) => {
    if (!current) return;
    const review = products.map(reviewFromProduct).filter(Boolean);
    const failed = products.filter((p) => !p.ok || !(p.pictures || []).length);
    current.error = failed.length ? `${failed.length} product page${failed.length === 1 ? '' : 's'} could not be read: ${failed.map((p) => p.error || p.url).join('; ')}` : null;
    current.state.review = review.length ? review : null;
    render();
  });
  on('supplier:pdf', (pdf) => {
    if (!current) return;
    current.state.pdf = pdf;
    current.state.scan = null;
    render();
  });
  on('supplier:scan', (scan) => {
    if (!current) return;
    scan.swatches.forEach((sw) => { sw.corners = null; });
    current.state.scan = scan;
    current.state.selected = scan.swatches.length ? 0 : -1;
    current.state.ticked = new Set();
    render();
  });
  on('supplier:extracted', onExtracted);
  on('generate:job', onGenerateJob);
}
