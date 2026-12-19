import { useEffect, useState } from 'react';
import { DEFAULT_BACKEND_URL } from './backend';

/**
 * Whether selectors are saved for this site and request, asked of the backend
 * a moment after the url or fields stop changing. `info` is null until known.
 * Only asks while `enabled` (a mode that uses saved selectors is chosen).
 */
export function useSelectorStatus({ base, url, schema, enabled }) {
  const [state, setState] = useState({ state: 'idle', info: null });

  useEffect(() => {
    if (!enabled || !url || !schema) {
      setState({ state: 'idle', info: null });
      return undefined;
    }
    const controller = new AbortController();
    setState((s) => ({ state: 'loading', info: s.info }));
    const timer = setTimeout(async () => {
      try {
        const response = await fetch(`${(base || DEFAULT_BACKEND_URL).replace(/\/$/, '')}/selectors/status`, {
          method: 'POST',
          signal: controller.signal,
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ url, schema_description: schema }),
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        setState({ state: 'ready', info: await response.json() });
      } catch (err) {
        if (err.name !== 'AbortError') setState({ state: 'error', info: null });
      }
    }, 400);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [base, url, schema, enabled]);

  return state;
}
