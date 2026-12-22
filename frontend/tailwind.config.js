/** @type {import('tailwindcss').Config} */
const token = (name) => `rgb(var(--${name}) / <alpha-value>)`;
const tokens = ['bg', 'surface', 'subtle', 'line', 'line2', 'fg', 'muted', 'faint', 'hl', 'pencil', 'ok', 'warn'];

export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: Object.fromEntries(tokens.map((name) => [name, token(name)])),
      fontFamily: {
        serif: ['"Instrument Serif"', 'Georgia', 'serif'],
        sans: ['"Schibsted Grotesk Variable"', 'ui-sans-serif', 'system-ui', '-apple-system', 'Segoe UI', 'sans-serif'],
        mono: ['"IBM Plex Mono"', 'ui-monospace', 'Menlo', 'Consolas', 'monospace'],
      },
      boxShadow: {
        sheet: '0 1px 0 rgb(20 33 61 / 0.05), 0 10px 28px -14px rgb(20 33 61 / 0.3)',
        pop: '0 20px 50px -12px rgb(0 0 0 / 0.35)',
      },
    },
  },
  plugins: [],
};
