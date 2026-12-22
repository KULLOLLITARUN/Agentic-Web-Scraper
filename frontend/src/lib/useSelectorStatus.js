import { useEffect, useState } from 'react';
import { DEFAULT_BACKEND_URL } from './backend.js';

const DELAY = 400; // ms after the last keystroke
const NO_ANSWER = { question: null, info: null, failed: false };

/**
 * Whether selectors are saved for this site and request, asked of the backend
 * a moment after the url or fields stop changing. Only asks while `enabled` (a
 * mode that uses saved selectors is chosen). `state` is idle, loading, ready
 * or error; `info` is the backend's answer once ready.
 */
export function useSelectorStatus({ base, url, schema, enabled }) {
  const [answer, setAnswer] = useState(NO_ANSWER);
  const question = enabled && url && schema ? JSON.stringify([base, url, schema]) : null;

  useEffect(() => {
    if (!question) return undefined;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const response = await fetch(`${(base || DEFAULT_BACKEND_URL).replace(/\/$/, '')}/selectors/status`, {
          method: 'POST',
          signal: controller.signal,
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ url, schema_description: schema }),
        });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        setAnswer({ question, info: await response.json(), failed: false });
      } catch (err) {
        if (err.name !== 'AbortError') setAnswer({ question, info: null, failed: true });
      }
    }, DELAY);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [question, base, url, schema]);

  if (!question) return { state: 'idle', info: null };
  if (answer.question !== question) return { state: 'loading', info: null }; // an answer about something else
  return { state: answer.failed ? 'error' : 'ready', info: answer.info };
}
