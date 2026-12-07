import { on, send } from './bridge.js';
import { $, button, el, openSheet } from './dom.js';
import { libraryCountText, librarySizeText, tagsText } from './library.js';

const state = { items: [], categories: [], total: 0, query: '', category: '', favorites: false, sort: 'name', open: null, confirmDelete: null, loaded: false };
let searchTimer;

function filters() {
  return { query: state.query, category: state.category, favorites: state.favorites, sort: state.sort };
}

export function refreshLibrary() {
  send('library:list', filters());
}

function thumb(item) {
  if (item.thumb) return el('img', { class: 'sm-card-thumb', src: item.thumb, alt: '', loading: 'lazy' });
  return el('span', { class: 'sm-card-thumb', style: `background:${item.color}` });
}

function editForm(item) {
  const name = el('input', { type: 'text', value: item.name, 'aria-label': 'Name' });
  const category = el('input', { type: 'text', value: item.category, list: 'lib-categories', 'aria-label': 'Category', placeholder: 'Category' });
  const tags = el('input', { type: 'text', value: tagsText(item.tags), 'aria-label': 'Tags', placeholder: 'Tags, comma separated' });
  return el('div', { class: 'sm-card-edit' }, name, category, tags,
    button('Save changes', () => send('library:update', { id: item.id, changes: { name: name.value, category: category.value, tags: tags.value } })));
}

function card(item) {
  const open = state.open === item.id;
  const deleting = state.confirmDelete === item.id;
  return el('li', { class: `sm-card${open ? ' is-open' : ''}` },
    el('button', { type: 'button', class: 'sm-card-main', title: 'Show actions', 'aria-expanded': String(open), onclick: () => { state.open = open ? null : item.id; state.confirmDelete = null; render(); } },
      thumb(item),
      el('span', { class: 'sm-card-name' }, item.name),
      el('span', { class: 'sm-small sm-muted' }, [item.category, librarySizeText(item)].filter(Boolean).join(' · ')),
      item.pbr ? el('span', { class: 'sm-badge sm-card-badge' }, 'PBR') : ''),
    el('button', {
      type: 'button', class: `sm-star${item.favorite ? ' is-on' : ''}`, title: item.favorite ? 'Remove from favourites' : 'Add to favourites',
      'aria-pressed': String(item.favorite), onclick: () => send('library:update', { id: item.id, changes: { favorite: !item.favorite } }),
    }, item.favorite ? '★' : '☆'),
    open ? el('div', { class: 'sm-card-actions' },
      button('Add to model', () => send('library:apply', { id: item.id }), { class: 'sm-button sm-button--primary', title: 'Adds the material and picks the Paint Bucket' }),
      button('Paint selection', () => send('library:apply', { id: item.id, paint: true })),
      editForm(item),
      deleting
        ? el('span', { class: 'sm-row' }, 'Delete from library?',
          button('Delete', () => send('library:delete', { id: item.id }), { class: 'sm-button sm-button--danger' }),
          button('Cancel', () => { state.confirmDelete = null; render(); }))
        : button('Delete…', () => { state.confirmDelete = item.id; render(); }, { class: 'sm-link sm-danger' })) : '');
}

function render() {
  const select = $('#lib-category');
  select.replaceChildren(el('option', { value: '' }, 'All categories'),
    ...state.categories.map((c) => el('option', { value: c.name, selected: c.name === state.category }, `${c.name} (${c.count})`)));
  $('#lib-categories').replaceChildren(...state.categories.map((c) => el('option', { value: c.name })));
  $('#lib-fav').classList.toggle('is-on', state.favorites);
  $('#lib-fav').setAttribute('aria-pressed', String(state.favorites));
  $('#lib-count').textContent = libraryCountText(state.items.length, state.total);
  $('#lib-grid').replaceChildren(...state.items.map(card));
  $('#lib-empty').hidden = state.total !== 0 || !state.loaded;
  $('#lib-nomatch').hidden = state.total === 0 || state.items.length > 0;
}

function importSheet() {
  const sheet = openSheet('Import a folder of textures');
  const category = el('input', { type: 'text', list: 'lib-categories', placeholder: 'e.g. Wood', 'aria-label': 'Category' });
  const tags = el('input', { type: 'text', placeholder: 'e.g. floor, oak', 'aria-label': 'Tags' });
  const width = el('input', { type: 'text', value: '1000mm', 'aria-label': 'Real-world width' });
  const recursive = el('input', { type: 'checkbox' });
  sheet.body.append(
    el('p', { class: 'sm-small sm-muted' }, 'Every image becomes a library material. Texture packs are recognised: files such as Wood_Color, Wood_Normal and Wood_Roughness become one PBR material.'),
    el('label', { class: 'sm-field' }, el('span', {}, 'Category'), category),
    el('label', { class: 'sm-field' }, el('span', {}, 'Tags'), tags),
    el('label', { class: 'sm-field' }, el('span', {}, 'Real-world width of each texture'), width),
    el('label', { class: 'sm-inline' }, recursive, el('span', {}, 'Include subfolders')),
    el('div', { class: 'sm-row sm-sheet-actions' },
      button('Choose folder…', () => {
        send('library:import_folder', { category: category.value, tags: tags.value, width: width.value, recursive: recursive.checked });
        sheet.close();
      }, { class: 'sm-button sm-button--primary' })));
}

// Sheet for saving model materials to the library.
export function openSaveSheet(names) {
  const sheet = openSheet(names.length === 1 ? `Save ${names[0]} to library` : `Save ${names.length} materials to library`);
  const category = el('input', { type: 'text', list: 'lib-categories', placeholder: 'e.g. Tiles', 'aria-label': 'Category' });
  const tags = el('input', { type: 'text', placeholder: 'e.g. bathroom, grey', 'aria-label': 'Tags' });
  sheet.body.append(
    el('p', { class: 'sm-small sm-muted' }, 'Saves the texture, its real-world size, colour and PBR maps.'),
    el('label', { class: 'sm-field' }, el('span', {}, 'Category'), category),
    el('label', { class: 'sm-field' }, el('span', {}, 'Tags'), tags),
    el('div', { class: 'sm-row sm-sheet-actions' },
      button('Save', () => { send('library:save', { names, category: category.value, tags: tags.value }); sheet.close(); }, { class: 'sm-button sm-button--primary' })));
  category.focus();
}

export function initLibrary(toast) {
  on('library:data', ({ items, categories, total }) => {
    Object.assign(state, { items, categories, total, loaded: true });
    if (state.open && !items.some((i) => i.id === state.open)) state.open = null;
    render();
  });
  on('library:done', ({ message }) => toast(message, 'ok'));
  on('library:refresh', () => refreshLibrary());
  on('library:busy', ({ message }) => toast(message, 'ok'));

  $('#lib-search').addEventListener('input', (e) => {
    state.query = e.target.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(refreshLibrary, 200);
  });
  $('#lib-category').addEventListener('change', (e) => { state.category = e.target.value; refreshLibrary(); });
  $('#lib-sort').addEventListener('change', (e) => { state.sort = e.target.value; refreshLibrary(); });
  $('#lib-fav').addEventListener('click', () => { state.favorites = !state.favorites; refreshLibrary(); });
  $('#lib-import').addEventListener('click', importSheet);
  $('#lib-refresh').addEventListener('click', refreshLibrary);
}
