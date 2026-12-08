import './styles.css';
import { on, send, callRuby } from './bridge.js';
import { aiText, coerceValue, engineText, optionLabel, QUALITY_FROM_SETTING, resolveTheme } from './state.js';
import { initMaterials, renderMaterials } from './materials-view.js';
import { initProcessing, setAiStatus, setDefaultQuality, setMaxPx } from './process-view.js';
import { initLibrary, refreshLibrary } from './library-view.js';
import { initGrout } from './grout-view.js';
import { initPbr } from './pbr-view.js';
import { initGenerator, openGenerator } from './generator-view.js';
import { initSupplier, openSupplier } from './supplier-view.js';
import { $ } from './dom.js';

let settingOptions = {};

// ----- Tabs -----
document.querySelectorAll('.sm-tab').forEach((tab) => {
  tab.addEventListener('click', () => {
    document.querySelectorAll('.sm-tab').forEach((t) => {
      const active = t === tab;
      t.classList.toggle('is-active', active);
      t.setAttribute('aria-selected', String(active));
      $(`#tab-${t.dataset.tab}`).hidden = !active;
    });
  });
});

// ----- Toast -----
let toastTimer;
function toast(message, kind = 'error') {
  const el = $('#toast');
  el.textContent = message;
  el.dataset.kind = kind;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 5000);
}

// ----- Theme -----
const darkQuery = window.matchMedia('(prefers-color-scheme: dark)');
let currentTheme = 'system';
function applyTheme() {
  document.documentElement.dataset.theme = resolveTheme(currentTheme, darkQuery.matches);
}
darkQuery.addEventListener('change', applyTheme);

// ----- Messages from Ruby -----
on('app:info', ({ version, sketchup, ruby, pbr }) => {
  $('#version').textContent = `v${version}`;
  $('#about-text').textContent =
    `SuperMats ${version} · SketchUp ${sketchup} · Ruby ${ruby} · PBR materials: ${pbr ? 'yes' : 'no (SketchUp 2025+)'}`;
});

on('engine:status', (status) => {
  $('#engine-status').textContent = engineText(status);
  $('#engine-dot').dataset.state = status.state;
  $('#engine-restart').disabled = status.state === 'starting';
});

on('settings:data', ({ values, options }) => {
  settingOptions = options;
  const form = $('#settings-form');
  Object.entries(values).forEach(([key, value]) => {
    const field = form.elements.namedItem(key);
    if (!field) return;
    if (field.type === 'checkbox') {
      field.checked = Boolean(value);
    } else {
      field.replaceChildren(...options[key].map((opt) => new Option(optionLabel(key, opt), String(opt))));
      field.value = String(value);
    }
    if (key === 'ui.theme') { currentTheme = value; applyTheme(); }
    if (key === 'processing.max_texture_px') setMaxPx(value);
    if (key === 'processing.quality') setDefaultQuality(QUALITY_FROM_SETTING[value]);
  });
});

on('ai:status', (status) => {
  setAiStatus(status);
  $('#ai-status').textContent = aiText(status);
  $('#ai-test').disabled = Boolean(status.testing);
});

on('settings:saved', ({ key, value }) => {
  $('#settings-status').textContent = 'Saved.';
  if (key === 'ui.theme') { currentTheme = value; applyTheme(); }
  if (key === 'processing.max_texture_px') setMaxPx(value);
  if (key === 'processing.quality') setDefaultQuality(QUALITY_FROM_SETTING[value]);
});

on('app:error', ({ message }) => toast(message));

// ----- User actions -----
$('#settings-form').addEventListener('change', (event) => {
  const field = event.target;
  const key = field.name;
  const value = field.type === 'checkbox' ? field.checked : coerceValue(settingOptions[key] || [], field.value);
  $('#settings-status').textContent = 'Saving…';
  send('settings:set', { key, value });
});

$('#engine-restart').addEventListener('click', () => send('engine:restart'));
$('#ai-test').addEventListener('click', () => send('ai:test'));
$('#open-log').addEventListener('click', () => callRuby('openLogFolder'));

// Each part starts on its own: an error in one must never stop the panel
// from saying hello to SketchUp (app:ready), or nothing would load.
[
  () => initMaterials(toast),
  () => initProcessing(toast, renderMaterials),
  () => initLibrary(toast),
  () => initPbr(),
  () => initGrout(toast),
  () => initGenerator(toast, refreshLibrary),
  () => $('#mat-new').addEventListener('click', () => openGenerator()),
  () => initSupplier(toast, refreshLibrary),
  () => $('#mat-supplier').addEventListener('click', () => openSupplier()),
  () => applyTheme(),
].forEach((init) => {
  try { init(); } catch (err) { console.error('[SuperMats] init failed', err); }
});
send('app:ready');
refreshLibrary();
