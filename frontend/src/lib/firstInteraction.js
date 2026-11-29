// Run work at the visitor's first interaction instead of at page load.
//
// Lookups that only personalise the page for a person (their country for the
// offer currency) are not part of loading it. Deferring them keeps "one request
// per page": a crawler that renders the page never interacts, so it never
// triggers them, and a real visitor triggers them with the first pointer move,
// touch, key press or scroll.
const EVENTS = ["pointerdown", "pointermove", "touchstart", "keydown", "wheel", "scroll"];
const waiting = new Set();
let interacted = false;
let installed = false;

function fire() {
  interacted = true;
  EVENTS.forEach((name) => window.removeEventListener(name, fire, true));
  const callbacks = [...waiting];
  waiting.clear();
  callbacks.forEach((callback) => { try { callback(); } catch { /* one consumer must not block the others */ } });
}

export function onFirstInteraction(callback) {
  if (typeof window === "undefined") return () => {};
  if (interacted) { callback(); return () => {}; }
  waiting.add(callback);
  if (!installed) {
    installed = true;
    EVENTS.forEach((name) => window.addEventListener(name, fire, { capture: true, passive: true }));
  }
  return () => waiting.delete(callback);
}

export const hasInteracted = () => interacted;
