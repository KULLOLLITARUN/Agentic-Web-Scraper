import { useLayoutEffect, useState } from 'react';
import { wipe } from './motion.js';

const KEY = 'studio_theme'; // read before the first paint by the script in index.html

/** The theme ('light' | 'dark') and a switch for it, kept in this browser. */
export function useTheme() {
  const [theme, setTheme] = useState(() => (document.documentElement.classList.contains('dark') ? 'dark' : 'light'));
  useLayoutEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark');
    try {
      localStorage.setItem(KEY, theme);
    } catch {
      // storage unavailable (private window); the theme still applies for this visit
    }
  }, [theme]);
  return [theme, () => wipe(() => setTheme(theme === 'dark' ? 'light' : 'dark'))];
}
