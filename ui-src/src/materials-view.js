import { on, send } from './bridge.js';
import { $, el } from './dom.js';
import { openSaveSheet } from './library-view.js';
import { isBusy, openProcessing, progressOf } from './process-view.js';
import { openGrout } from './grout-view.js';
import { openPbr, openScatter } from './pbr-view.js';
import { progressText } from './processing.js';
import { duplicateText, filterAndSort, pickedText, summary, textureText, usageText, withPicked } from './materials.js';

const state = { items: [], duplicates: [], query: '', sort: 'name', checked: new Set(), open: null, picked: [], pickedSource: 'selection', pickedOnly: false };

function swatch(item) {
  if (item.thumb) return el('img', { class: 'sm-thumb', src: item.thumb, alt: '' });
  return el('span', { class: 'sm-thumb', style: `background:${item.color};opacity:${item.alpha}` });
}

function details(item) {
  const nameInput = el('input', { type: 'text', value: item.name, 'aria-label': 'Material name' });
  const widthInput = el('input', { type: 'text', placeholder: 'e.g. 1000mm', value: item.texture ? item.texture.size_text.split(' × ')[0] : '', 'aria-label': 'Texture width' });
  return el('div', { class: 'sm-details' },
    el('div', { class: 'sm-row' }, nameInput,
      el('button', { type: 'button', class: 'sm-button', onclick: () => send('materials:rename', { name: item.name, new_name: nameInput.value }) }, 'Rename')),
    item.texture
      ? el('div', { class: 'sm-row' }, el('span', { class: 'sm-small sm-muted' }, 'Width'), widthInput,
        el('button', { type: 'button', class: 'sm-button', onclick: () => send('materials:set_size', { name: item.name, width: widthInput.value }) }, 'Set size'))
      : '',
    el('div', { class: 'sm-row sm-row--wrap' },
      el('button', { type: 'button', class: 'sm-button', onclick: () => send('materials:select', { name: item.name }) }, 'Select in model'),
      el('button', { type: 'button', class: 'sm-button', onclick: () => send('materials:replace', { name: item.name }) }, item.texture ? 'Replace texture…' : 'Add texture…'),
      el('button', { type: 'button', class: 'sm-button', onclick: () => send('materials:duplicate', { name: item.name }) }, 'Duplicate'),
      item.texture ? el('button', { type: 'button', class: 'sm-button', onclick: () => send('materials:export', { names: [item.name] }) }, 'Export…') : '',
      el('button', { type: 'button', class: 'sm-button', onclick: () => openSaveSheet([item.name]) }, 'Save to library…')),
    item.texture
      ? el('div', { class: 'sm-row sm-row--wrap' },
        el('button', { type: 'button', class: 'sm-button sm-button--primary', disabled: isBusy(item.name), onclick: () => openProcessing(item.name) }, 'Process texture…'),
        state.pbrSupported ? el('button', { type: 'button', class: 'sm-button', disabled: isBusy(item.name), onclick: () => openPbr(item) }, 'PBR maps…') : '',
        el('button', { type: 'button', class: 'sm-button', disabled: isBusy(item.name), onclick: () => openGrout(item), title: 'Lay it out as tiles or planks with grout joints' }, 'Grout…'),
        el('button', { type: 'button', class: 'sm-button', disabled: isBusy(item.name), onclick: () => openScatter(item) }, 'Randomize across faces…'),
        item.revertable ? el('button', { type: 'button', class: 'sm-button', disabled: isBusy(item.name), onclick: () => send('process:revert', { name: item.name }) }, 'Revert to original') : '')
      : el('p', { class: 'sm-small sm-muted' }, 'This is a colour-only material. Add a texture to resize, upscale, adjust or make it seamless.'));
}

function row(item) {
  const checked = state.checked.has(item.name);
  const open = state.open === item.name;
  const picked = state.picked.includes(item.name);
  return el('li', { class: `sm-item${open ? ' is-open' : ''}${item.uses === 0 ? ' is-unused' : ''}${picked ? ' is-picked' : ''}`, 'data-name': item.name },
    el('div', { class: 'sm-item-head' },
      el('input', { type: 'checkbox', checked, 'aria-label': `Select ${item.name}`, onchange: (e) => toggleCheck(item.name, e.target.checked) }),
      swatch(item),
      el('button', { type: 'button', class: 'sm-item-main', 'aria-expanded': String(open), onclick: () => { state.open = open ? null : item.name; render(); } },
        el('span', { class: 'sm-item-name' }, item.name, item.pbr ? el('span', { class: 'sm-badge' }, 'PBR') : '',
          item.revertable ? el('span', { class: 'sm-badge sm-badge--muted', title: 'Processed by SuperMats; the original is kept' }, 'Edited') : '',
          isBusy(item.name) ? el('span', { class: 'sm-badge sm-badge--busy' }, progressOf(item.name) ? progressText(progressOf(item.name).fraction) : 'Processing…') : ''),
        el('span', { class: 'sm-small sm-muted' }, `${usageText(item.uses)} · ${textureText(item.texture)}`))),
    open ? details(item) : '');
}

function toggleCheck(name, on) {
  if (on) state.checked.add(name); else state.checked.delete(name);
  renderBulk();
}

function renderBulk() {
  const names = [...state.checked];
  $('#mat-bulk').hidden = names.length === 0;
  $('#mat-bulk-count').textContent = `${names.length} selected`;
  const target = $('#mat-merge-target');
  target.replaceChildren(...names.map((n) => new Option(n, n)));
  $('#mat-merge').disabled = names.length < 2;
}

function renderDuplicates() {
  const box = $('#mat-duplicates');
  box.hidden = state.duplicates.length === 0;
  if (box.hidden) return;
  box.replaceChildren(el('strong', {}, duplicateText(state.duplicates)),
    ...state.duplicates.map((group) => el('div', { class: 'sm-row sm-row--wrap' },
      el('span', { class: 'sm-small' }, group.join(', ')),
      el('button', { type: 'button', class: 'sm-button sm-button--small', onclick: () => send('materials:merge', { sources: group.slice(1), target: group[0] }) }, `Merge into ${group[0]}`))));
}

export function renderMaterials() {
  render();
}

function render() {
  const items = withPicked(filterAndSort(state.items, state.query, state.sort), state.picked, state.pickedOnly);
  $('#mat-list').replaceChildren(...items.map(row));
  const empty = $('#mat-empty');
  empty.textContent = 'No materials match.';
  empty.hidden = items.length > 0;
  $('#mat-summary').textContent = summary(state.items);
  renderDuplicates();
  renderBulk();
  renderPicked();
}

function renderPicked() {
  const bar = $('#mat-picked');
  bar.hidden = state.picked.length === 0;
  $('#mat-picked-text').textContent = pickedText(state.picked.length, state.pickedSource);
  const only = $('#mat-picked-only');
  only.hidden = state.picked.length < 2 && !state.pickedOnly;
  only.textContent = state.pickedOnly ? 'Show all' : 'Show only these';
  only.setAttribute('aria-pressed', String(state.pickedOnly));
}

// Highlight what the user selected in SketchUp; open it when it's one.
function setPicked(names, source) {
  const known = new Set(state.items.map((i) => i.name));
  state.picked = names.filter((n) => known.has(n));
  state.pickedSource = source;
  if (!state.picked.length) state.pickedOnly = false;
  if (state.picked.length === 1) state.open = state.picked[0];
  render();
  if (state.picked.length) {
    const first = [...document.querySelectorAll('#mat-list .sm-item')].find((li) => li.dataset.name === state.picked[0]);
    first?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }
}

export function initMaterials(toast) {
  on('materials:data', ({ items, duplicates, pbr_supported: pbrSupported }) => {
    state.pbrSupported = Boolean(pbrSupported);
    state.items = items;
    state.duplicates = duplicates || [];
    const names = new Set(items.map((i) => i.name));
    state.checked = new Set([...state.checked].filter((n) => names.has(n)));
    if (state.open && !names.has(state.open)) state.open = null;
    render();
  });
  on('materials:done', ({ message }) => toast(message, 'ok'));
  on('materials:picked', ({ names, source }) => setPicked(names, source));
  $('#mat-picked-only').addEventListener('click', () => { state.pickedOnly = !state.pickedOnly; render(); });
  $('#mat-picked-clear').addEventListener('click', () => { state.picked = []; state.pickedOnly = false; render(); });

  $('#mat-search').addEventListener('input', (e) => { state.query = e.target.value; render(); });
  $('#mat-sort').addEventListener('change', (e) => { state.sort = e.target.value; render(); });
  $('#mat-import').addEventListener('click', () => send('materials:import'));
  $('#mat-purge').addEventListener('click', () => send('materials:purge'));
  $('#mat-refresh').addEventListener('click', () => send('materials:list'));
  $('#mat-clear').addEventListener('click', () => { state.checked.clear(); render(); });
  $('#mat-export').addEventListener('click', () => send('materials:export', { names: [...state.checked] }));
  $('#mat-save-lib').addEventListener('click', () => openSaveSheet([...state.checked]));
  $('#mat-merge').addEventListener('click', () => {
    const target = $('#mat-merge-target').value;
    const sources = [...state.checked].filter((n) => n !== target);
    send('materials:merge', { sources, target });
    state.checked.clear();
  });
}
