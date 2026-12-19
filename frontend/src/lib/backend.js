// Where the app looks for the backend when the user hasn't set another address
// in Settings. The launchers set VITE_BACKEND_URL from MARKPULL_PORT; without
// it, the backend's usual port is used.
export const DEFAULT_BACKEND_URL = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';
