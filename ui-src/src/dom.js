// Tiny DOM helpers shared by the views.

export const $ = (sel) => document.querySelector(sel);

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  Object.entries(attrs).forEach(([k, v]) => {
    if (k === 'class') node.className = v;
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (k === 'value' || k === 'checked') node[k] = v;
    else if (v !== undefined && v !== null && v !== false) node.setAttribute(k, v === true ? '' : v);
  });
  children.flat().forEach((c) => {
    if (c === '' || c === null || c === undefined || c === false) return;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  });
  return node;
}

export function button(label, onclick, extra = {}) {
  return el('button', { type: 'button', class: 'sm-button', onclick, ...extra }, label);
}

// Modal sheet over the panel. Returns { body, close }.
export function openSheet(title, onClose) {
  const body = el('div', { class: 'sm-sheet-body' });
  const close = () => {
    overlay.remove();
    document.removeEventListener('keydown', onKey);
    onClose?.();
  };
  const onKey = (e) => { if (e.key === 'Escape') close(); };
  const overlay = el('div', { class: 'sm-overlay', role: 'dialog', 'aria-label': title },
    el('div', { class: 'sm-sheet' },
      el('div', { class: 'sm-sheet-head' },
        el('h2', {}, title),
        el('button', { type: 'button', class: 'sm-link', 'aria-label': 'Close', onclick: close }, '✕')),
      body));
  document.addEventListener('keydown', onKey);
  document.body.append(overlay);
  return { body, close };
}
