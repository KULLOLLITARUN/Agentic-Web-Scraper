import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// The launchers set VITE_BACKEND_URL from MARKPULL_PORT; 8001 is the default.
const backend = process.env.VITE_BACKEND_URL || 'http://localhost:8001';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/scrape': {
        target: backend,
        changeOrigin: true,
      },
      '/health': {
        target: backend,
        changeOrigin: true,
      },
    },
  },
});
