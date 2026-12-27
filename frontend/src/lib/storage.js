// localStorage as JSON. Storage can be missing or full (a private window, a
// long history); the app then keeps working without it.

export function loadJson(key) {
  try {
    return JSON.parse(localStorage.getItem(key) || 'null');
  } catch {
    return null;
  }
}

/** Whether it was saved. */
export function saveJson(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false; // nothing else depends on it
  }
}
