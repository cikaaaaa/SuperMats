import { on, send } from './bridge.js';
import { $, button, el, openSheet } from './dom.js';
import {
  defaultGroutState, detectText, groutName, groutParams, groutProblem, moduleText, ORIGINS, PATTERNS, sizeLabels,
} from './grout.js';
import { progressText } from './processing.js';
import { createViewer } from './viewer3d.js';

// Grout… sheet: find (and optionally remove) grout already in the texture,
// choose tile size, joint, colour, pattern and start point, see it in 3D,
// then OK makes a new material and puts it on the selected faces.
let current = null; // { name, sheet, detected, saved, state, viewer, preview, req, timer, picked, running }
let reqCounter = 0;
let notify = () => {};

function num(label, key, { min = 0, max = 5000, step = 1, suffix = 'mm' } = {}) {
  return el('label', { class: 'sm-field' }, el('span', {}, label),
    el('span', { class: 'sm-inline' },
      el('input', { type: 'number', min, max, step, value: current.state[key], oninput: (e) => { current.state[key] = e.target.value; changed(); } }),
      el('span', { class: 'sm-small sm-muted' }, suffix)));
}

function check(label, key, after) {
  return el('label', { class: 'sm-field sm-field--check' },
    el('input', { type: 'checkbox', checked: Boolean(current.state[key]), onchange: (e) => { current.state[key] = e.target.checked; after?.(); } }),
    el('span', {}, label));
}

function existingGrout() {
  const { detected, state } = current;
  const manual = (key, label) => el('label', { class: 'sm-inline sm-small' }, label,
    el('input', { type: 'number', min: 0, max: 50, value: state.manual[key] || '', placeholder: 'auto', style: 'width:64px', oninput: (e) => { state.manual[key] = Number(e.target.value) || 0; redetect(); } }));
  return el('fieldset', { class: 'sm-fieldset' }, el('legend', {}, 'Grout already in the texture'),
    detected?.overlay ? el('img', { class: 'sm-grout-found', src: detected.overlay, alt: 'Grout lines found, marked in colour' }) : '',
    el('p', { class: 'sm-small', id: 'grout-found' }, detectText(detected)),
    detected?.found ? check('Remove it and use the clean tiles', 'remove_grout', () => { render(); changed(); }) : '',
    detected?.found && !state.remove_grout
      ? el('p', { class: 'sm-small sm-danger' }, 'The old grout lines will show inside your new tiles. Tick "Remove it" unless the new tiles are the same size as the old ones.')
      : '',
    el('div', { class: 'sm-row sm-row--wrap' },
      el('span', { class: 'sm-small sm-muted' }, 'Wrong count? Tiles in the picture:'),
      manual('cols', 'across'), manual('rows', 'down')));
}

function layout() {
  const s = current.state;
  const [lw, lh] = sizeLabels(s.pattern);
  return el('fieldset', { class: 'sm-fieldset' }, el('legend', {}, 'Tiles and joints'),
    el('label', { class: 'sm-field' }, el('span', {}, 'Pattern'),
      el('select', { onchange: (e) => { s.pattern = e.target.value; nameFollows(); render(); changed(); } },
        PATTERNS.map(([v, t]) => el('option', { value: v, selected: v === s.pattern }, t)))),
    el('div', { class: 'sm-row sm-row--wrap' },
      num(lw, 'tile_w', { min: 10 }), num(lh, 'tile_h', { min: 10 }), num('Joint', 'joint', { max: 50, step: 0.5 })),
    el('div', { class: 'sm-row sm-row--wrap' },
      el('label', { class: 'sm-field' }, el('span', {}, 'Grout colour'),
        el('input', { type: 'color', value: s.grout_color, oninput: (e) => { s.grout_color = e.target.value; changed(); } })),
      el('label', { class: 'sm-field' }, el('span', {}, 'Tile-to-tile variation'),
        el('input', { type: 'range', min: 0, max: 100, value: s.variation, oninput: (e) => { s.variation = Number(e.target.value); changed(); } })),
      button('New arrangement', () => { s.seed = (Number(s.seed) % 100000) + 1; changed(); }, { title: 'Shuffle which part of the texture each tile shows' })));
}

function placement() {
  const s = current.state;
  return el('fieldset', { class: 'sm-fieldset' }, el('legend', {}, 'Setting out in SketchUp'),
    el('label', { class: 'sm-field' }, el('span', {}, 'Start the tiles from'),
      el('select', { onchange: (e) => { s.origin = e.target.value; render(); } },
        ORIGINS.map(([v, t]) => el('option', { value: v, selected: v === s.origin }, t)))),
    s.origin === 'point'
      ? el('div', { class: 'sm-row' },
        button('Pick in model', () => send('grout:pick_point', {})),
        el('span', { class: 'sm-small', id: 'grout-picked' }, current.picked ? 'Start point chosen ✓' : 'Not chosen yet'))
      : '',
    check('Draw the setting-out lines (on the "SuperMats setting out" tag)', 'lines'),
    check('Also save the grout alone as a transparent PNG', 'grout_png'));
}

function output() {
  const s = current.state;
  return el('fieldset', { class: 'sm-fieldset' }, el('legend', {}, 'New material'),
    el('label', { class: 'sm-field' }, el('span', {}, 'Name'),
      el('input', { type: 'text', id: 'grout-name', value: s.new_name, oninput: (e) => { s.new_name = e.target.value; current.nameEdited = true; updateActions(); } })),
    el('div', { class: 'sm-row sm-row--wrap' },
      check('Save to library', 'to_library', render),
      s.to_library ? el('input', { type: 'text', value: s.category, 'aria-label': 'Category', placeholder: 'Category', oninput: (e) => { s.category = e.target.value; } }) : ''),
    el('p', { class: 'sm-small sm-muted' },
      current.faces
        ? `It will be painted on the ${current.faces} selected face${current.faces === 1 ? '' : 's'}. ${current.name} itself is not changed.`
        : `No faces selected: the material is created and you can paint it on later. ${current.name} itself is not changed.`));
}

function viewerBox() {
  return el('div', { class: 'sm-pbr-3d' },
    el('div', { class: 'sm-pbr-stage' },
      el('canvas', { id: 'grout-canvas', 'aria-label': 'Live 3D preview: drag to turn' }),
      el('img', { id: 'grout-flat', alt: 'Preview', hidden: true })),
    el('div', { class: 'sm-row sm-row--wrap sm-small' },
      el('label', { class: 'sm-inline' }, 'Repeats',
        el('input', { type: 'range', min: 1, max: 4, step: 1, value: 2, oninput: (e) => current.viewer?.setTiles(Number(e.target.value)) })),
      el('span', { id: 'grout-status', class: 'sm-muted' }, 'Loading preview…')));
}

function render() {
  const keepViewer = $('#grout-canvas')?.closest('.sm-pbr-3d');
  current.sheet.body.replaceChildren(
    keepViewer || viewerBox(),
    existingGrout(),
    layout(),
    placement(),
    output(),
    el('div', { class: 'sm-job', id: 'grout-job', hidden: !current.running, 'aria-live': 'polite' },
      el('progress', { max: 1, value: 0 }),
      el('span', { class: 'sm-small', id: 'grout-job-text' }, 'Starting…'),
      button('Cancel', () => send('grout:cancel', {}), { class: 'sm-button sm-button--small' })),
    el('p', { class: 'sm-small sm-error', id: 'grout-problem' }),
    el('div', { class: 'sm-row sm-sheet-actions' },
      button('OK, apply grout', apply, { id: 'grout-apply', class: 'sm-button sm-button--primary' }),
      button('Cancel', () => current.sheet.close())));
  if (!keepViewer) {
    current.viewer = createViewer($('#grout-canvas'));
    if (current.viewer) { current.viewer.setShape('plane'); current.viewer.setTiles(2); } else $('#grout-canvas').hidden = true;
  }
  updateActions();
}

function updateActions() {
  const problem = groutProblem(current.state, { picked: Boolean(current.picked) });
  const btn = $('#grout-apply');
  if (btn) btn.disabled = Boolean(problem) || current.running || !current.preview;
  const p = $('#grout-problem');
  if (p) p.textContent = current.running ? '' : (problem || '');
}

function nameFollows() {
  if (!current.nameEdited) current.state.new_name = groutName(current.name, current.state);
}

function changed() {
  if (!current) return;
  nameFollows();
  const input = $('#grout-name');
  if (input && !current.nameEdited) input.value = current.state.new_name;
  updateActions();
  clearTimeout(current.timer);
  current.timer = setTimeout(requestPreview, 300);
}

function redetect() {
  clearTimeout(current.detectTimer);
  current.detectTimer = setTimeout(() => send('grout:open', { name: current.name, manual: current.state.manual }), 400);
}

function requestPreview() {
  if (!current) return;
  current.req = ++reqCounter;
  const status = $('#grout-status');
  if (status) status.textContent = 'Updating preview…';
  send('grout:preview', { name: current.name, req: current.req, params: groutParams(current.state) });
}

function showPreview() {
  const p = current.preview;
  if (current.viewer) current.viewer.setMaps({ color: p.color, normal: p.maps?.normal, roughness: p.maps?.roughness, ao: p.maps?.ao });
  else { const img = $('#grout-flat'); img.hidden = false; img.src = p.color; }
  const notes = (p.notes || []).join(' ');
  $('#grout-status').textContent = [moduleText(p), notes].filter(Boolean).join(' ');
}

function apply() {
  if (!current || groutProblem(current.state, { picked: Boolean(current.picked) })) return;
  const s = current.state;
  send('grout:apply', {
    name: current.name, new_name: s.new_name.trim(), params: groutParams(s), origin: s.origin,
    lines: s.lines, grout_png: s.grout_png, to_library: s.to_library, category: s.category,
  });
}

function setRunning(running) {
  current.running = running;
  const job = $('#grout-job');
  if (job) job.hidden = !running;
  updateActions();
}

export function openGrout(item) {
  const sheet = openSheet(`Grout: ${item.name}`, () => {
    if (current?.running) send('grout:cancel', {});
    current?.viewer?.dispose();
    current = null;
  });
  current = { name: item.name, sheet, detected: null, saved: null, state: defaultGroutState(null), picked: false, running: false };
  sheet.body.append(viewerBox(), el('p', { class: 'sm-small' }, detectText(null)));
  current.viewer = createViewer($('#grout-canvas'));
  if (current.viewer) { current.viewer.setShape('plane'); current.viewer.setTiles(2); } else $('#grout-canvas').hidden = true;
  send('grout:open', { name: item.name });
}

export function initGrout(toast) {
  if (toast) notify = toast;
  on('grout:detected', (reply) => {
    if (!current) return;
    // Opened on a material SuperMats grouted before: start again from the
    // original texture, with the settings used last time.
    if (reply.saved && reply.saved.source && reply.saved.source !== reply.name && !current.saved) {
      current.saved = reply.saved;
      current.name = reply.saved.source;
      send('grout:open', { name: current.name });
      return;
    }
    if (reply.name !== current.name) return;
    const first = !current.detected;
    current.detected = reply;
    current.faces = reply.faces;
    if (first) {
      current.state = defaultGroutState(reply, current.saved);
      current.state.new_name = groutName(current.name, current.state);
    } else if (!reply.found) current.state.remove_grout = false;
    render();
    requestPreview();
  });
  on('grout:preview', (reply) => {
    if (!current || reply.req !== current.req) return;
    if (reply.error) { $('#grout-status').textContent = reply.error; return; }
    current.preview = reply;
    showPreview();
    updateActions();
  });
  on('grout:picked', ({ ok }) => {
    if (!current) return;
    current.picked = Boolean(ok) || current.picked;
    const label = $('#grout-picked');
    if (label) label.textContent = current.picked ? 'Start point chosen ✓' : 'Not chosen yet';
    updateActions();
  });
  on('grout:progress', ({ fraction, message }) => {
    const job = $('#grout-job');
    if (!current || !job) return;
    job.querySelector('progress').value = fraction;
    $('#grout-job-text').textContent = progressText(fraction, message);
  });
  on('grout:job', ({ state, message }) => {
    if (!current) {
      if (state === 'done' && message) notify(message, 'ok');
      if (state === 'error' && message) notify(message);
      return;
    }
    if (state === 'running') { setRunning(true); return; }
    setRunning(false);
    if (state === 'error') {
      const p = $('#grout-problem');
      if (p) p.textContent = message;
      else current.sheet.body.append(el('p', { class: 'sm-small sm-error' }, message));
      return;
    }
    const { sheet } = current;
    sheet.close();
    if (message) notify(message, 'ok');
  });
}
