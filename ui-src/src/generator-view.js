import { on, send } from './bridge.js';
import { $, button, el, openSheet } from './dom.js';
import { canCreate, defaultGeneratorState, generatorRequest, kindInfo, MATERIAL_KINDS, realSizeText } from './generators.js';
import { progressText } from './processing.js';
import { createViewer } from './viewer3d.js';

// "New material" sheet: pick a kind (tiles, brick, …, own picture, plain
// colour), tune it with a live 3D preview, then add it to the model and/or
// save it to the library.
let current = null; // { state, sheet, viewer, req, timer, running, progress }
let reqCounter = 0;
let quiet = false; // true while another sheet creates many materials and reports itself

export function setQuietCreates(value) { quiet = Boolean(value); }

function field(f) {
  const p = current.state.params;
  if (f.type === 'color') {
    return el('label', { class: 'sm-inline sm-colorfield' }, el('span', {}, f.label),
      el('input', { type: 'color', value: p[f.key], oninput: (e) => { p[f.key] = e.target.value; changed(); } }));
  }
  if (f.type === 'select') {
    return el('label', { class: 'sm-inline' }, el('span', {}, f.label),
      el('select', { onchange: (e) => { p[f.key] = e.target.value; changed(); } },
        f.options.map(([v, t]) => el('option', { value: v, selected: p[f.key] === v }, t))));
  }
  const out = el('output', {}, `${p[f.key]}${f.suffix}`);
  return el('label', { class: 'sm-slider' }, el('span', {}, f.label),
    el('input', { type: 'range', min: f.min, max: f.max, step: f.step, value: p[f.key],
      oninput: (e) => { p[f.key] = Number(e.target.value); out.textContent = `${p[f.key]}${f.suffix}`; changed(); } }),
    out);
}

function kindPicker() {
  return el('div', { class: 'sm-kinds', role: 'radiogroup', 'aria-label': 'Kind of material' },
    MATERIAL_KINDS.map((k) => el('button', {
      type: 'button', role: 'radio', class: `sm-kind${k.kind === current.state.kind ? ' is-active' : ''}`,
      'aria-checked': String(k.kind === current.state.kind),
      onclick: () => switchKind(k.kind),
    }, k.label)));
}

function switchKind(kind) {
  const keep = current.state;
  current.state = { ...defaultGeneratorState(kind), to_model: keep.to_model, to_library: keep.to_library, category: keep.category, size: keep.size };
  current.preview = null;
  render();
  changed();
}

function text(label, key, attrs = {}) {
  const s = current.state;
  return el('label', { class: 'sm-field' }, el('span', {}, label),
    el('input', { ...attrs, value: s[key] ?? '', oninput: (e) => { s[key] = attrs.type === 'number' ? Number(e.target.value) : e.target.value; updateButtons(); if (key === 'width_mm') $('#gen-size-text').textContent = realSizeText(s.width_mm); } }));
}

function check(label, key) {
  const s = current.state;
  return el('label', { class: 'sm-inline' },
    el('input', { type: 'checkbox', checked: Boolean(s[key]), onchange: (e) => { s[key] = e.target.checked; render(); } }), el('span', {}, label));
}

function render() {
  const s = current.state;
  const info = kindInfo(s.kind);
  const isColor = s.kind === 'color';
  current.viewer?.dispose();
  current.viewer = null;
  current.sheet.body.replaceChildren(
    el('div', { class: 'sm-pbr-3d' },
      el('div', { class: 'sm-pbr-stage', id: 'gen-stage', style: isColor ? `background:${s.params.color}` : '' },
        isColor ? '' : el('canvas', { id: 'gen-canvas', 'aria-label': 'Live 3D preview: drag to turn' }),
        el('img', { id: 'gen-flat', alt: 'Preview', hidden: true })),
      el('p', { id: 'gen-status', class: 'sm-small sm-muted' }, isColor ? 'A plain colour, no texture.' : 'Making preview…')),
    kindPicker(),
    s.kind === 'image'
      ? el('fieldset', { class: 'sm-fieldset' }, el('legend', {}, 'Your picture'),
        el('div', { class: 'sm-row sm-row--wrap' },
          button(s.src ? 'Choose another picture…' : 'Choose picture…', () => send('generate:pick_image')),
          el('span', { class: 'sm-small sm-muted' }, s.src ? s.src.split(/[\\/]/).pop() : 'JPG, PNG, TIF, BMP…')),
        el('p', { class: 'sm-small sm-muted' }, 'Normal, roughness and AO maps are made from the picture. To make it seamless first, use Process texture after adding it.'))
      : '',
    info.fields.length ? el('fieldset', { class: 'sm-fieldset' }, el('legend', {}, 'Look'),
      ...info.fields.map(field),
      isColor || s.kind === 'image' ? '' : button('New variation', () => { s.seed = Math.floor(Math.random() * 1e6); changed(); }, { class: 'sm-button sm-button--small' }))
      : '',
    el('fieldset', { class: 'sm-fieldset' }, el('legend', {}, 'Material'),
      text('Name', 'name', { type: 'text', maxlength: 80 }),
      isColor ? '' : el('div', { class: 'sm-row sm-row--wrap' },
        text('Real width of the texture (mm)', 'width_mm', { type: 'number', min: 10, max: 100000, step: 10 }),
        el('span', { id: 'gen-size-text', class: 'sm-small sm-muted' }, realSizeText(s.width_mm))),
      isColor ? '' : el('label', { class: 'sm-inline' }, el('span', {}, 'Texture size'),
        el('select', { onchange: (e) => { s.size = Number(e.target.value); } },
          [[1024, '1024 px'], [2048, '2048 px'], [4096, '4096 px (4K)']].map(([v, t]) => el('option', { value: v, selected: s.size === v }, t)))),
      check('Add to this model', 'to_model'),
      check('Save to my library', 'to_library'),
      s.to_library ? text('Library category', 'category', { type: 'text', maxlength: 60, placeholder: 'e.g. Floors' }) : ''),
    el('div', { class: 'sm-job', id: 'gen-job', hidden: !current.running, 'aria-live': 'polite' },
      el('progress', { max: 1, value: current.progress?.fraction || 0 }),
      el('span', { class: 'sm-small' }, current.progress ? progressText(current.progress.fraction, current.progress.message) : 'Starting…')),
    el('div', { class: 'sm-row sm-row--wrap sm-sheet-actions' },
      button('Create material', create, { id: 'gen-create', class: 'sm-button sm-button--primary', disabled: !canCreate(s) || current.running })));
  if (!isColor) {
    current.viewer = createViewer($('#gen-canvas'));
    if (!current.viewer) $('#gen-canvas').hidden = true;
    showPreview();
  }
}

function updateButtons() {
  $('#gen-create')?.toggleAttribute('disabled', !canCreate(current.state) || current.running);
}

function showPreview() {
  const p = current.preview;
  if (!p) return;
  if (current.viewer) {
    current.viewer.setMaps({ color: p.color, normal: p.maps.normal, roughness: p.maps.roughness, ao: p.maps.ao });
  } else {
    const img = $('#gen-flat');
    img.hidden = false;
    img.src = p.shaded;
  }
  $('#gen-status').textContent = current.viewer ? 'Drag to turn. Seamless, with its own relief and shine.' : 'Lit preview (3D needs WebGL).';
}

function changed() {
  if (!current) return;
  updateButtons();
  const s = current.state;
  if (s.kind === 'color') { $('#gen-stage').style.background = s.params.color; return; }
  if (s.kind === 'image' && !s.src) { $('#gen-status').textContent = 'Choose a picture to start.'; return; }
  clearTimeout(current.timer);
  current.timer = setTimeout(() => {
    if (!current) return;
    current.req = ++reqCounter;
    send('generate:preview', { ...generatorRequest(current.state), req: current.req });
  }, 200);
}

function create() {
  current.running = true;
  current.progress = null;
  render();
  send('generate:create', generatorRequest(current.state));
}

// preset: values to start with, e.g. a supplier picture
// ({ src, name, width_mm, category, tags, source, to_library }).
export function openGenerator(kind = 'tiles', preset = {}) {
  const sheet = openSheet('New material', () => { current?.viewer?.dispose(); current = null; });
  current = { state: { ...defaultGeneratorState(kind), ...preset }, sheet, viewer: null, running: false };
  render();
  changed();
}

export function initGenerator(toast, onLibraryChanged) {
  on('generate:preview', (reply) => {
    if (!current || reply.req !== current.req) return;
    if (reply.error) { $('#gen-status').textContent = reply.error; return; }
    current.preview = reply;
    showPreview();
  });
  on('generate:image', ({ path }) => {
    if (!current || current.state.kind !== 'image') return;
    current.state.src = path;
    if (!current.state.name) current.state.name = path.split(/[\\/]/).pop().replace(/\.[^.]+$/, '');
    render();
    changed();
  });
  on('generate:progress', (p) => {
    if (!current) return;
    current.progress = p;
    const job = $('#gen-job');
    if (job) { job.querySelector('progress').value = p.fraction; job.querySelector('span').textContent = progressText(p.fraction, p.message); }
  });
  on('generate:job', ({ state, message, library }) => {
    if (!current) { if (state === 'done' && !quiet) toast(message, 'ok'); return; }
    current.running = state === 'running';
    if (state === 'done') {
      toast(message, 'ok');
      if (library) onLibraryChanged?.();
      current.sheet.close();
    } else if (state === 'error') {
      render();
    }
  });
}
