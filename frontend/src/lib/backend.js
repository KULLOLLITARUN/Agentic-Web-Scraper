// Where the app looks for the backend when the user hasn't set another address
// in Settings. The launchers set VITE_BACKEND_URL from MARKPULL_PORT; without
// it, the backend's usual port is used. VITE_BACKEND_URL=same-origin means the
// backend serves this page too (a public server), so the page's own address is used.
const configured = import.meta.env?.VITE_BACKEND_URL;
export const DEFAULT_BACKEND_URL =
  configured === 'same-origin' ? window.location.origin : configured || 'http://localhost:8001';
