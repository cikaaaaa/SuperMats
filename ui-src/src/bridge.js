// Message bridge between the dialog and the Ruby side.
// Ruby -> JS: Ruby calls window.SuperMats.receive({type, payload}).
// JS -> Ruby: send(type, payload) calls the 'message' action callback.

const listeners = new Map();

export function send(type, payload = {}) {
  callRuby('message', JSON.stringify({ type, payload }));
}

export function callRuby(name, ...args) {
  if (window.sketchup && typeof window.sketchup[name] === 'function') {
    window.sketchup[name](...args);
  } else {
    console.info('[SuperMats dev]', name, ...args);
  }
}

export function on(type, handler) {
  if (!listeners.has(type)) listeners.set(type, []);
  listeners.get(type).push(handler);
}

export function receive(message) {
  const { type, payload } = typeof message === 'string' ? JSON.parse(message) : message;
  (listeners.get(type) || []).forEach((handler) => handler(payload));
}

if (typeof window !== 'undefined') window.SuperMats = { receive };
