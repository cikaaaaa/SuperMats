import { on, send } from './bridge.js';
import { $, button, el, openSheet } from './dom.js';
import { defaultPbrState, PBR_MAP_CHOICES, pbrRequest } from './processing.js';
import { isBusy, jobStatus, onJob } from './process-view.js';

// PBR maps sheet: preview of the maps and of the lit result, sliders,
// Apply (adds the maps to the SketchUp material), Remove and Export.
let current = null; // { name, item, state, sheet, req, timer }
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

function mapCheck([key, label]) {
  const maps = current.state.maps;
  return el('label', { class: 'sm-inline' },
    el('input', { type: 'checkbox', checked: maps[key], onchange: (e) => { maps[key] = e.target.checked; changed(); } }), el('span', {}, label));
}

function figure(id, caption) {
  return el('figure', {}, el('img', { id, alt: caption }), el('figcaption', {}, caption));
}

function render() {
  const { item, state } = current;
  current.sheet.body.replaceChildren(
    el('div', { class: 'sm-pbr-grid' },
      figure('pbr-shaded', 'Result (lit)'), figure('pbr-normal', 'Normal'),
      figure('pbr-roughness', 'Roughness'), figure('pbr-ao', 'AO')),
    el('p', { id: 'pbr-status', class: 'sm-small sm-muted' }, 'Loading preview…'),
    el('fieldset', { class: 'sm-fieldset' }, el('legend', {}, 'Maps to add'),
      el('div', { class: 'sm-row sm-row--wrap' }, ...PBR_MAP_CHOICES.map(mapCheck))),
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

function changed() {
  if (!current) return;
  $('#pbr-apply')?.toggleAttribute('disabled', isBusy(current.name) || !pbrRequest(current.state).maps.length);
  clearTimeout(current.timer);
  current.timer = setTimeout(requestPreview, 250);
}

function requestPreview() {
  if (!current) return;
  current.req = ++reqCounter;
  const req = pbrRequest(current.state);
  send('process:pbr_preview', { name: current.name, req: current.req, params: req.params, maps: ['normal', 'roughness', 'ao'] });
}

function apply() {
  const req = pbrRequest(current.state);
  send('process:pbr_apply', { name: current.name, ...req });
}

export function openPbr(item) {
  current = { name: item.name, item, state: defaultPbrState(), sheet: openSheet(`PBR maps: ${item.name}`, () => { current = null; }) };
  render();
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
    $('#pbr-shaded').src = reply.shaded;
    ['normal', 'roughness', 'ao'].forEach((k) => { if (reply.maps[k]) $(`#pbr-${k}`).src = reply.maps[k]; });
    $('#pbr-status').textContent = 'Preview of the lit result and the maps.';
  });
  onJob((name, state) => {
    if (!current || name !== current.name) return;
    $('#pbr-apply')?.toggleAttribute('disabled', state === 'running');
    if (state === 'done') current.sheet.close();
  });
}
