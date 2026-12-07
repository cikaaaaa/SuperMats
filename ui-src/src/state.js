// Pure helpers, unit-tested with node:test (no DOM needed).

export const SETTING_LABELS = {
  'processing.max_texture_px': (v) => `${v} px${v === 8192 ? ' (8K)' : v === 4096 ? ' (4K)' : ''}`,
  'ui.theme': (v) => ({ system: 'Same as Windows', light: 'Light', dark: 'Dark' })[v] ?? v,
  log_level: (v) => ({ debug: 'Everything (debug)', info: 'Normal', warn: 'Warnings only', error: 'Errors only' })[v] ?? v,
};

export function optionLabel(key, value) {
  const fn = SETTING_LABELS[key];
  return fn ? fn(value) : String(value);
}

export function engineText(status) {
  switch (status.state) {
    case 'running':
      return `Image engine ${status.version} running`;
    case 'outdated':
      return `Old image engine ${status.version} running (expected ${status.expected}). Close SketchUp completely and reopen it.`;
    case 'starting':
      return 'Image engine: starting…';
    case 'error':
      return `Image engine not available: ${status.message}`;
    default:
      return 'Image engine: unknown';
  }
}

// Values from a <select> are strings; convert back to the setting's type
// using its list of allowed options.
export function coerceValue(options, raw) {
  const match = options.find((o) => String(o) === String(raw));
  return match === undefined ? raw : match;
}

export function resolveTheme(theme, prefersDark) {
  if (theme === 'light' || theme === 'dark') return theme;
  return prefersDark ? 'dark' : 'light';
}
