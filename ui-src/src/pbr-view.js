import { on, send } from './bridge.js';
import { $, button, el, openSheet } from './dom.js';
import { defaultPbrState, mapTip, pbrRequest, RENDERERS } from './processing.js';
import { isBusy, jobStatus, onJob } from './process-view.js';
import { applyPreview, loadPreview, previewControls } from './preview-controls.js';
import { createViewer } from './viewer3d.js';

const $$ = (sel) => document.querySelectorAll(sel);

// PBR maps sheet: preview of the maps and of the lit result, sliders,
// Apply (adds the maps to the SketchUp material), Remove and Export.
let current = null; // { name, item, state, sheet, req, timer, viewer, preview, look, controls }
const RENDERER_KEY = 'supermats.renderer';
let reqCounter = 0;

function slider(label, key, min, max, step = 1, suffix = '') {
  const s = current.state;
  const out = el('output', {}, `${s[key]}${suffix}`);
  return el('label', { class: 'sm-slider' }, el('span', {}, label),
    el('input', { type: 'range', min, max, step, value: s[key], oninput: (e) => { s[key] = Number(e.target.value); out.textContent = `${s[key]}${suffix}`; changed(); } }),
    out);
}

function check(label, key) {
  const s = current.state;
  return el('label', { class: 'sm-inline' },
    el('input', { type: 'checkbox', checked: Boolean(s[key]), onchange: (e) => { s[key] = e.target.checked; changed(); } }), el('span', {}, label));
}

function renderer() {
  try { return localStorage.getItem(RENDERER_KEY) || 'sketchup'; } catch { return 'sketchup'; }
}

// One card per map: thumbnail, what it does, where it goes in the chosen
// renderer, and (for the maps SuperMats adds) whether to add it.
function mapCard(kind) {
  const tip = mapTip(kind, renderer());
  const maps = current.state.maps;
  const addable = kind in maps;
  return el('div', { class: 'sm-mapcard', 'data-map': kind },
    kind === 'metallic'
      ? el('div', { class: 'sm-mapthumb sm-mapthumb--flat', id: 'pbr-thumb-metallic' })
      : el('img', { class: 'sm-mapthumb', id: `pbr-thumb-${kind}`, alt: tip.title }),
    el('div', { class: 'sm-mapinfo' },
      el('div', { class: 'sm-row' }, el('strong', {}, tip.title),
        el('span', { class: 'sm-inline sm-small' },
          addable ? el('label', { class: 'sm-inline' },
            el('input', { type: 'checkbox', checked: maps[kind], onchange: (e) => { maps[kind] = e.target.checked; changed(); } }), 'Add') : '',
          button('Export…', () => exportMap(kind), {
            class: 'sm-button sm-button--small', 'data-export': kind, disabled: isBusy(current.name),
            title: `Save the ${tip.title.toLowerCase()} map as a file, with the settings above, at full size`,
          }))),
      el('span', { class: 'sm-small sm-muted' }, tip.what),
      el('span', { class: 'sm-small sm-mapwhere' }, '→ ', tip.where)));
}

// Saves one map as a file, made with the current settings (it does not need
// to be applied first).
function exportMap(kind) {
  const req = pbrRequest(current.state);
  send('process:pbr_export_map', { name: current.name, kind, preset: $('#pbr-preset')?.value || 'standard', params: req.params, metallic: req.metallic });
}

function mapCards() {
  return ['color', 'normal', 'roughness', 'ao', 'metallic', 'height'].map(mapCard);
}

function viewerBox() {
  return el('div', { class: 'sm-pbr-3d' },
    el('div', { class: 'sm-pbr-stage' },
      el('canvas', { id: 'pbr-canvas', 'aria-label': 'Live 3D preview: drag to turn, wheel to zoom' }),
      el('img', { id: 'pbr-shaded', alt: 'Lit preview', hidden: true })),
    el('div', { class: 'sm-row sm-row--wrap sm-small' },
      el('select', { 'aria-label': 'Shape', onchange: (e) => current.viewer?.setShape(e.target.value) },
        el('option', { value: 'sphere' }, 'Sphere'), el('option', { value: 'cube' }, 'Cube'), el('option', { value: 'plane' }, 'Flat panel')),
      el('label', { class: 'sm-inline' }, 'Repeats',
        el('input', { type: 'range', min: 1, max: 4, step: 1, value: 1, oninput: (e) => current.viewer?.setTiles(Number(e.target.value)) })),
      el('span', { id: 'pbr-status', class: 'sm-muted' }, 'Loading preview…')),
    current.controls.node);
}

function render() {
  const { item, state } = current;
  current.sheet.body.replaceChildren(
    viewerBox(),
    el('fieldset', { class: 'sm-fieldset' }, el('legend', {}, 'Surface relief'),
      slider('Bump strength', 'normal_strength', 0, 10, 0.5),
      slider('Fine detail', 'detail', 0, 100, 1, '%'),
      check('Invert (dark parts stick out)', 'invert_height'),
      slider('AO strength', 'ao_strength', 0, 100, 1, '%')),
    el('fieldset', { class: 'sm-fieldset' }, el('legend', {}, 'Shine'),
      slider('Roughness', 'roughness_base', 0, 100, 1, '%'),
      slider('Variation', 'roughness_variation', 0, 100, 1, '%'),
      check('Invert variation', 'invert_roughness'),
      slider('Metallic', 'metallic', 0, 100, 5, '%')),
    el('fieldset', { class: 'sm-fieldset' }, el('legend', {}, 'Maps and where to use them'),
      el('label', { class: 'sm-inline sm-small' }, 'Show slots for',
        el('select', { onchange: (e) => { try { localStorage.setItem(RENDERER_KEY, e.target.value); } catch { /* private mode */ } refreshCards(); } },
          RENDERERS.map(([v, t]) => el('option', { value: v, selected: v === renderer() }, t)))),
      el('div', { id: 'pbr-cards', class: 'sm-mapcards' }, ...mapCards())),
    el('p', { class: 'sm-small sm-muted' }, 'Maps are made from the texture on this computer. The colour texture is not changed. Ctrl+Z removes the maps again.'),
    jobStatus(current.name),
    el('div', { class: 'sm-row sm-row--wrap sm-sheet-actions' },
      button('Apply to material', apply, { id: 'pbr-apply', class: 'sm-button sm-button--primary', disabled: isBusy(current.name) || !pbrRequest(state).maps.length }),
      item.pbr ? button('Remove maps', () => send('process:pbr_remove', { name: current.name })) : '',
      el('span', { class: 'sm-inline' },
        el('select', { id: 'pbr-preset', 'aria-label': 'File names' },
          el('option', { value: 'standard' }, 'Names: _BaseColor, _Normal…'),
          el('option', { value: 'vray' }, 'Names: _Diffuse, _Normal… (V-Ray)'),
          el('option', { value: 'short' }, 'Names: _col, _nrm…')),
        button('Export maps…', () => send('process:pbr_export', { name: current.name, preset: $('#pbr-preset').value })))));
}

function refreshCards() {
  $('#pbr-cards')?.replaceChildren(...mapCards());
  showThumbs();
}

function showThumbs() {
  const p = current?.preview;
  if (!p) return;
  const thumbs = { color: p.color, ...p.maps };
  Object.entries(thumbs).forEach(([k, url]) => { const img = $(`#pbr-thumb-${k}`); if (img && url) img.src = url; });
  const metal = $('#pbr-thumb-metallic');
  if (metal) { const v = Math.round(255 * (1 - current.state.metallic / 100)); metal.style.background = `rgb(${255 - v},${255 - v},${255 - v})`; }
}

// The 3D view shows what Apply would give: only the ticked maps.
function updateViewer() {
  const p = current?.preview;
  if (!p) return;
  const on = current.state.maps;
  if (current.viewer) {
    current.viewer.setMaps({ color: p.color, normal: on.normal && p.maps.normal, roughness: on.roughness && p.maps.roughness, ao: on.ao && p.maps.ao });
    current.viewer.setMetallic(current.state.metallic / 100);
  } else {
    const img = $('#pbr-shaded');
    img.hidden = false;
    img.src = p.shaded;
  }
}

function changed() {
  if (!current) return;
  updateViewer();
  showThumbs();
  $('#pbr-apply')?.toggleAttribute('disabled', isBusy(current.name) || !pbrRequest(current.state).maps.length);
  clearTimeout(current.timer);
  current.timer = setTimeout(requestPreview, 250);
}

function requestPreview() {
  if (!current) return;
  current.req = ++reqCounter;
  const req = pbrRequest(current.state);
  send('process:pbr_preview', { name: current.name, req: current.req, params: req.params, maps: ['normal', 'roughness', 'ao', 'height'] });
}

function apply() {
  const req = pbrRequest(current.state);
  send('process:pbr_apply', { name: current.name, ...req });
}

export function openPbr(item) {
  const sheet = openSheet(`PBR maps: ${item.name}`, () => { current?.viewer?.dispose(); current = null; });
  current = { name: item.name, item, state: defaultPbrState(), sheet, look: loadPreview() };
  current.controls = previewControls(current.look, () => current?.viewer);
  render();
  current.viewer = createViewer($('#pbr-canvas'), { onZoom: (z) => current?.controls.zoomChanged(z) });
  if (current.viewer) applyPreview(current.viewer, current.look);
  else { $('#pbr-canvas').hidden = true; current.controls.node.hidden = true; }
  requestPreview();
}

// Randomize across faces: small sheet with count and strength.
export function openScatter(item) {
  let open = true;
  const sheet = openSheet(`Randomize across faces: ${item.name}`, () => { open = false; });
  const count = el('select', { 'aria-label': 'Versions' }, [2, 3, 4, 6].map((n) => el('option', { value: n, selected: n === 3 }, `${n + 1} versions (original + ${n})`)));
  const strength = el('input', { type: 'range', min: 10, max: 100, value: 50, 'aria-label': 'Strength' });
  sheet.body.append(
    el('p', { class: 'sm-small' }, `First select the faces painted with ${item.name} (for example a floor). Each face gets the original or one of the new versions at random, so the pattern doesn't repeat.`),
    el('label', { class: 'sm-field' }, el('span', {}, 'Number of versions'), count),
    el('label', { class: 'sm-field' }, el('span', {}, 'How different'), strength),
    jobStatus(item.name),
    el('div', { class: 'sm-row sm-sheet-actions' },
      button('Apply to selected faces', () => send('process:scatter', { name: item.name, count: Number(count.value), strength: Number(strength.value) }), { class: 'sm-button sm-button--primary' })));
  const close = (name, state) => { if (open && name === item.name && state === 'done') sheet.close(); };
  onJob(close);
}

export function initPbr() {
  on('process:pbr_preview', (reply) => {
    if (!current || reply.name !== current.name || reply.req !== current.req) return;
    if (reply.error) { $('#pbr-status').textContent = reply.error; return; }
    current.preview = reply;
    updateViewer();
    showThumbs();
    $('#pbr-status').textContent = current.viewer ? 'Drag to turn, wheel to zoom. Shows the ticked maps.' : 'Lit preview (3D needs WebGL).';
  });
  onJob((name, state) => {
    if (!current || name !== current.name || !state) return; // no state = progress only
    if (state === 'done') { current.sheet.close(); return; }
    const running = state === 'running';
    $('#pbr-apply')?.toggleAttribute('disabled', running || !pbrRequest(current.state).maps.length);
    $$('[data-export]').forEach((b) => b.toggleAttribute('disabled', running));
  });
}
