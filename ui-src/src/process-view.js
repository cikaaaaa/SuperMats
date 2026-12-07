import { on, send } from './bridge.js';
import { $, button, el, openSheet } from './dom.js';
import { buildSteps, canApply, defaultProcessState, progressText, resultText, SIZE_CHOICES, undoTitle } from './processing.js';
import { aiText } from './state.js';

// The processing sheet: one material, live before/after preview.
let current = null; // { name, state, sheet, req, timer, preview }
let maxPx = 8192;
let defaultQuality = 'auto';
let aiStatus = null;
let reqCounter = 0;
const busy = new Set();
const progress = new Map(); // name -> { fraction, message }

export function isBusy(name) {
  return busy.has(name);
}

export function progressOf(name) {
  return progress.get(name);
}

export function setMaxPx(value) {
  maxPx = Number(value) || 8192;
}

// Upscale quality new sheets start with (from Settings).
export function setDefaultQuality(value) {
  defaultQuality = value || 'auto';
}

export function setAiStatus(status) {
  aiStatus = status;
}

function newState() {
  return { ...defaultProcessState(), upscaleQuality: defaultQuality };
}

function upscaleHint(s) {
  if (s.upscaleQuality === 'basic') return `High-quality resampling and sharpening, up to ${maxPx} px.`;
  return `${aiText(aiStatus)} Up to ${maxPx} px.`;
}

// Basic and Local AI side by side on a small crop (4x, actual pixels).
function compareBox() {
  const c = current.compare;
  if (!c) return '';
  if (c.loading) return el('p', { class: 'sm-small sm-muted' }, 'Comparing on a small crop…');
  if (c.error) return el('p', { class: 'sm-small' }, c.error);
  return el('div', { class: 'sm-compare sm-compare--zoom' },
    el('figure', {}, el('img', { alt: 'Basic upscale', src: c.basic }), el('figcaption', {}, 'Basic')),
    el('figure', {}, el('img', { alt: 'Local AI upscale', src: c.ai }),
      el('figcaption', {}, c.device ? `Local AI (${c.device === 'gpu' ? 'graphics card' : 'processor'})` : 'Local AI not available')));
}

function slider(label, key, min, max, step = 1, suffix = '') {
  const s = current.state;
  const out = el('output', {}, `${s[key]}${suffix}`);
  return el('label', { class: 'sm-slider' },
    el('span', {}, label),
    el('input', {
      type: 'range', min, max, step, value: s[key],
      oninput: (e) => { s[key] = Number(e.target.value); out.textContent = `${s[key]}${suffix}`; changed(); },
    }),
    out);
}

function select(label, key, options) {
  const s = current.state;
  return el('label', { class: 'sm-inline' }, el('span', {}, label),
    // Re-render: a choice can show or hide other controls (Factor, Quality…).
    el('select', { onchange: (e) => { s[key] = e.target.value; render(); changed(); } },
      options.map(([value, text]) => el('option', { value, selected: String(s[key]) === String(value) }, text))));
}

function check(label, key, onChange) {
  const s = current.state;
  return el('label', { class: 'sm-inline' },
    el('input', { type: 'checkbox', checked: Boolean(s[key]), onchange: (e) => { s[key] = e.target.checked; onChange?.(); changed(); } }),
    el('span', {}, label));
}

function cropInputs() {
  const crop = current.state.crop;
  const field = (side, label) => el('label', { class: 'sm-crop' }, el('span', {}, label),
    el('input', { type: 'number', min: 0, max: 45, step: 1, value: crop[side], oninput: (e) => { crop[side] = Math.min(45, Math.max(0, Number(e.target.value) || 0)); changed(); } }));
  return el('div', { class: 'sm-crops' }, field('left', 'Left'), field('top', 'Top'), field('right', 'Right'), field('bottom', 'Bottom'));
}

function section(title, ...children) {
  return el('fieldset', { class: 'sm-fieldset' }, el('legend', {}, title), ...children);
}

function render() {
  const s = current.state;
  const sizeOptions = [['keep', 'Keep size'], ['resize', 'Resize to…'], ['upscale', 'Upscale…']];
  const body = current.sheet.body;
  body.replaceChildren(
    el('div', { class: 'sm-compare' },
      el('figure', {}, el('img', { id: 'proc-before', alt: 'Before', src: current.preview?.before || '' }), el('figcaption', {}, 'Before')),
      el('figure', {},
        current.tiled
          ? el('div', { id: 'proc-after', class: 'sm-tiled', style: `background-image:url("${current.preview?.after || ''}")`, role: 'img', 'aria-label': 'After, tiled 3×3' })
          : el('img', { id: 'proc-after', alt: 'After', src: current.preview?.after || '' }),
        el('figcaption', {}, 'After ', el('label', { class: 'sm-inline sm-small' },
          el('input', { type: 'checkbox', checked: Boolean(current.tiled), onchange: (e) => { current.tiled = e.target.checked; render(); } }), '3×3 tiles')))),
    el('p', { id: 'proc-result', class: 'sm-small sm-muted' }, current.preview ? resultText(current.preview, maxPx) : 'Loading preview…'),
    section('Size',
      el('div', { class: 'sm-row sm-row--wrap' },
        select('', 'size', sizeOptions),
        s.size === 'resize' ? select('Longest side', 'resizeTo', SIZE_CHOICES.filter((n) => n <= maxPx).map((n) => [n, `${n} px`])) : '',
        s.size === 'upscale' ? select('Factor', 'upscale', [[2, '2×'], [4, '4×']]) : '',
        s.size === 'upscale' ? select('Quality', 'upscaleQuality', [['auto', 'Best available'], ['ai', 'Local AI'], ['basic', 'Basic']]) : ''),
      s.size === 'upscale' ? el('p', { class: 'sm-small sm-muted' }, upscaleHint(s), ' ',
        s.upscaleQuality !== 'basic' ? button('Compare Basic and AI', compare, { class: 'sm-link' }) : '') : '',
      s.size === 'upscale' ? compareBox() : ''),
    section('Adjust',
      slider('Brightness', 'brightness', -100, 100),
      slider('Contrast', 'contrast', -100, 100),
      slider('Saturation', 'saturation', -100, 100),
      slider('Hue', 'hue', -180, 180, 1, '°')),
    section('Rotate, flip and crop',
      el('div', { class: 'sm-row sm-row--wrap' },
        select('Rotate', 'rotate', [[0, '0°'], [90, '90°'], [180, '180°'], [270, '270°']]),
        check('Flip horizontally', 'flipH'),
        check('Flip vertically', 'flipV')),
      el('p', { class: 'sm-small sm-muted' }, 'Crop (% from each edge)'),
      cropInputs()),
    section('Tiling',
      check('Make seamless', 'seamless', render),
      s.seamless ? el('div', {}, select('Edges', 'seamlessMode', [['organic', 'Organic (hides the join)'], ['blend', 'Straight blend']]),
        slider('Edge blend', 'blend', 5, 50, 1, '%')) : '',
      check('Randomize (subtle variation)', 'randomize', render),
      s.randomize ? el('div', {}, slider('Strength', 'strength', 0, 100),
        button('New variation', () => { s.seed = Math.floor(Math.random() * 1e6); changed(); }, { class: 'sm-button sm-button--small' })) : ''),
    section('Save as',
      el('div', { class: 'sm-row sm-row--wrap' },
        select('Format', 'format', [['auto', 'Same as original'], ['jpg', 'JPG (smaller)'], ['png', 'PNG (lossless)']]),
        s.format === 'jpg' ? slider('Quality', 'quality', 50, 100) : '')),
    el('p', { class: 'sm-small sm-muted' }, 'The result is saved as a new file. Your original texture is kept and you can revert at any time.'),
    jobStatus(current.name),
    el('div', { class: 'sm-row sm-row--wrap sm-sheet-actions' },
      button('Apply', apply, { id: 'proc-apply', class: 'sm-button sm-button--primary', disabled: !canApply(s) }),
      el('span', { class: 'sm-inline' },
        button('Create variations', variations, { id: 'proc-vars' }),
        el('select', { id: 'proc-count', 'aria-label': 'Number of variations' }, [2, 3, 4, 6, 8].map((n) => el('option', { value: n, selected: n === 4 }, `${n}`)))),
      button('Reset', () => { current.state = newState(); current.compare = null; render(); changed(); })));
}

// Progress bar and Cancel button while a job runs on this material.
export function jobStatus(name) {
  const running = busy.has(name);
  const p = progress.get(name);
  return el('div', { class: 'sm-job', 'data-job': name, hidden: !running, 'aria-live': 'polite' },
    el('progress', { max: 1, value: p ? p.fraction : 0 }),
    el('span', { class: 'sm-small' }, p ? progressText(p.fraction, p.message) : 'Starting…'),
    button('Cancel', () => send('process:cancel', { name }), { class: 'sm-button sm-button--small' }));
}

function updateStatus(name) {
  document.querySelectorAll('.sm-job').forEach((node) => {
    if (node.dataset.job === name) node.replaceWith(jobStatus(name));
  });
}

function changed() {
  if (!current) return;
  $('#proc-apply')?.toggleAttribute('disabled', !canApply(current.state) || busy.has(current.name));
  clearTimeout(current.timer);
  current.timer = setTimeout(requestPreview, 250);
}

function requestPreview() {
  if (!current) return;
  current.req = ++reqCounter;
  send('process:preview', { name: current.name, steps: buildSteps(current.state), req: current.req });
}

function compare() {
  current.compare = { loading: true };
  render();
  send('process:ai_compare', { name: current.name });
}

function apply() {
  const s = current.state;
  send('process:apply', { name: current.name, steps: buildSteps(s), format: s.format, quality: s.quality, title: undoTitle(s) });
}

function variations() {
  const s = current.state;
  const count = Number($('#proc-count').value);
  const steps = buildSteps({ ...s, randomize: false });
  send('process:variations', { name: current.name, count, strength: s.strength, steps, format: s.format, quality: s.quality });
}

export function openProcessing(name) {
  current = { name, state: newState(), sheet: openSheet(`Process: ${name}`, () => { current = null; }), preview: null };
  render();
  requestPreview();
}

// Other sheets (PBR, randomize across faces) follow jobs too.
const jobListeners = [];
export function onJob(fn) {
  jobListeners.push(fn);
}

export function initProcessing(toast, refreshList) {
  on('process:preview', (reply) => {
    if (!current || reply.name !== current.name || reply.req !== current.req) return; // stale
    if (reply.error) { $('#proc-result').textContent = reply.error; return; }
    current.preview = reply;
    $('#proc-before').src = reply.before;
    const after = $('#proc-after');
    if (after.tagName === 'IMG') after.src = reply.after;
    else after.style.backgroundImage = `url("${reply.after}")`;
    $('#proc-result').textContent = resultText(reply, maxPx);
  });
  on('process:ai_compare', (reply) => {
    if (!current || reply.name !== current.name || !current.compare) return;
    current.compare = reply;
    render();
  });
  on('process:progress', ({ name, fraction, message }) => {
    progress.set(name, { fraction, message });
    updateStatus(name);
    jobListeners.forEach((fn) => fn(name));
    refreshList();
  });
  on('process:job', ({ name, state, message }) => {
    if (state === 'running') busy.add(name); else busy.delete(name);
    progress.delete(name);
    const mine = current && current.name === name;
    updateStatus(name);
    if (mine) {
      ['#proc-apply', '#proc-vars'].forEach((id) => $(id)?.toggleAttribute('disabled', state === 'running'));
    }
    jobListeners.forEach((fn) => fn(name, state));
    if (state === 'done') {
      toast(message, 'ok');
      if (mine) current.sheet.close();
    } else if (state === 'error') {
      toast(message);
    } else if (state === 'cancelled') {
      toast(message, 'ok');
    }
    refreshList();
  });
}
