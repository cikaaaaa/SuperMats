import { button, el } from './dom.js';
import { clampZoom, ZOOM_MAX, ZOOM_MIN } from './viewer3d.js';

// Zoom and lighting controls under a 3D preview. The settings are kept
// between sessions, so the preview opens the way it was last left.
const KEY = 'supermats.preview3d';

export function defaultPreview() {
  return {
    zoom: 1,
    studio: 100,
    left: { on: false, color: '#ffd9a8', strength: 60 },
    right: { on: false, color: '#a8c8ff', strength: 60 },
  };
}

const HEX = /^#[0-9a-f]{6}$/i;
const pct = (v, fallback) => (Number.isFinite(Number(v)) && v !== null && v !== '' ? Math.max(0, Math.min(100, Number(v))) : fallback);

// Cleans settings read back from storage; anything odd falls back to the default.
export function sanitizePreview(raw) {
  const d = defaultPreview();
  const r = raw && typeof raw === 'object' ? raw : {};
  const light = (side) => {
    const l = r[side] && typeof r[side] === 'object' ? r[side] : {};
    return {
      on: typeof l.on === 'boolean' ? l.on : d[side].on,
      color: HEX.test(l.color) ? l.color.toLowerCase() : d[side].color,
      strength: pct(l.strength, d[side].strength),
    };
  };
  return {
    zoom: r.zoom === undefined ? d.zoom : clampZoom(r.zoom),
    studio: pct(r.studio, d.studio),
    left: light('left'),
    right: light('right'),
  };
}

export function loadPreview() {
  try { return sanitizePreview(JSON.parse(localStorage.getItem(KEY) || 'null')); } catch { return defaultPreview(); }
}

function savePreview(p) {
  try { localStorage.setItem(KEY, JSON.stringify(p)); } catch { /* private mode */ }
}

// Pushes all settings to the viewer.
export function applyPreview(viewer, p) {
  if (!viewer) return;
  viewer.setZoom(p.zoom);
  viewer.setStudio(p.studio);
  viewer.setLight('left', p.left);
  viewer.setLight('right', p.right);
}

// Builds the controls. getViewer() returns the live viewer (or null).
// Returns { node, zoomChanged(zoom) }: call zoomChanged when the wheel zoomed.
export function previewControls(p, getViewer) {
  const zoomOut = el('output', { class: 'sm-zoom-value' }, `${Math.round(p.zoom * 100)}%`);
  const zoomRange = el('input', {
    type: 'range', min: ZOOM_MIN * 100, max: ZOOM_MAX * 100, step: 5, value: Math.round(p.zoom * 100), 'aria-label': 'Zoom',
    oninput: (e) => setZoom(Number(e.target.value) / 100),
  });
  function showZoom() {
    zoomRange.value = Math.round(p.zoom * 100);
    zoomOut.textContent = `${Math.round(p.zoom * 100)}%`;
  }
  function setZoom(z) {
    p.zoom = clampZoom(z);
    getViewer()?.setZoom(p.zoom);
    showZoom();
    savePreview(p);
  }

  function lightControls(side, label) {
    const l = p[side];
    const update = () => { getViewer()?.setLight(side, l); savePreview(p); };
    const color = el('input', { type: 'color', value: l.color, 'aria-label': `${label} colour`, disabled: !l.on, oninput: (e) => { l.color = e.target.value; update(); } });
    const strength = el('input', {
      type: 'range', min: 0, max: 100, step: 5, value: l.strength, class: 'sm-light-range', 'aria-label': `${label} strength`, disabled: !l.on,
      oninput: (e) => { l.strength = Number(e.target.value); update(); },
    });
    return el('span', { class: 'sm-inline sm-light' },
      el('label', { class: 'sm-inline' },
        el('input', { type: 'checkbox', checked: l.on, onchange: (e) => { l.on = e.target.checked; color.disabled = !l.on; strength.disabled = !l.on; update(); } }),
        label),
      color, strength);
  }

  const node = el('div', { class: 'sm-preview-controls sm-small' },
    el('div', { class: 'sm-row sm-row--wrap' },
      el('span', { class: 'sm-inline' }, 'Zoom',
        button('−', () => setZoom(Math.round((p.zoom - 0.25) * 4) / 4), { class: 'sm-button sm-button--small', 'aria-label': 'Zoom out', title: 'Zoom out (or use the mouse wheel)' }),
        zoomRange,
        button('+', () => setZoom(Math.round((p.zoom + 0.25) * 4) / 4), { class: 'sm-button sm-button--small', 'aria-label': 'Zoom in', title: 'Zoom in (or use the mouse wheel)' }),
        zoomOut,
        button('Reset', () => setZoom(1), { class: 'sm-button sm-button--small', title: 'Back to 100%' }))),
    el('div', { class: 'sm-row sm-row--wrap' },
      el('span', { class: 'sm-inline' }, 'Studio light',
        el('input', {
          type: 'range', min: 0, max: 100, step: 5, value: p.studio, class: 'sm-light-range', 'aria-label': 'Studio light',
          title: 'Turn the studio light down to see the coloured lights on their own',
          oninput: (e) => { p.studio = Number(e.target.value); getViewer()?.setStudio(p.studio); savePreview(p); },
        })),
      lightControls('left', 'Light from left'),
      lightControls('right', 'Light from right')));

  return {
    node,
    zoomChanged(z) { p.zoom = clampZoom(z); showZoom(); savePreview(p); },
  };
}
