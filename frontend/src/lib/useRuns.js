import { useState } from 'react';
import { sameRequest } from './request.js';
import { loadJson, saveJson } from './storage.js';

const HISTORY = 'ai_scraper_history';
const SAVED = 'ai_scraper_saved';
const COUNT = 'ai_scraper_run_count';
const MAX_HISTORY = 25;
const MAX_SAVED = 50;

const list = (key) => {
  const value = loadJson(key);
  return Array.isArray(value) ? value : [];
};

/** Past runs, requests kept to run again, and the run counter. All live in this browser. */
export function useRuns() {
  const [history, setHistory] = useState(() => list(HISTORY));
  const [saved, setSaved] = useState(() => list(SAVED));
  // History keeps only the last runs, so the run number ("No. 0042") has its own counter.
  const [count, setCount] = useState(() => Number(loadJson(COUNT)) || list(HISTORY).length);

  const keepSaved = (next) => {
    setSaved(next);
    saveJson(SAVED, next);
  };

  return {
    history,
    saved,
    count,
    countRun() {
      setCount(count + 1);
      saveJson(COUNT, count + 1);
    },
    /** Keep a finished run; one that was continued takes the place of its first part. */
    addRun(entry) {
      setHistory((prev) => {
        const next = [entry, ...prev.filter((r) => r.id !== entry.id)].slice(0, MAX_HISTORY);
        // The records matter more than their links when the browser's space runs out.
        if (!saveJson(HISTORY, next)) saveJson(HISTORY, next.map((r) => ({ ...r, links: undefined })));
        return next;
      });
    },
    clearHistory() {
      setHistory([]);
      saveJson(HISTORY, []);
    },
    /** Keep a request to run again; 'exists' when it's already kept. */
    saveRequest(request) {
      if (saved.some((s) => sameRequest(s, request))) return 'exists';
      keepSaved([{ id: Date.now(), ...request }, ...saved].slice(0, MAX_SAVED));
      return 'saved';
    },
    deleteSaved: (id) => keepSaved(saved.filter((s) => s.id !== id)),
  };
}
