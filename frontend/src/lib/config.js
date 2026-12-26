// The user's settings (AI key, model, backend address, page text limit).

import { DEFAULT_BACKEND_URL } from './backend.js';
import { CEILINGS, HOSTED, limitChars } from './hosted.js';
import { loadJson, saveJson } from './storage.js';

const KEY = 'ai_scraper_config';
const VERSION = 5;

export const MIN_CHARS = 1000;
export const MAX_CHARS = HOSTED ? CEILINGS.maxChars : 200000;

export const DEFAULT_CONFIG = { apiKey: '', model: '', backendUrl: DEFAULT_BACKEND_URL, maxChars: 40000 };

// Until version 5 the model was saved under the AI provider's own name.
const OLD_MODELS = { 'openai/gpt-oss-120b': 'best', 'openai/gpt-oss-20b': 'fast', 'qwen/qwen3.8-27b': 'other' };

/** Settings saved by an older version of the app, brought up to date. */
export function migrate(saved) {
  const next = { ...saved };
  const version = saved.version || 0;
  // The first UI saved its placeholder model as if the user chose it; treat it as "auto".
  if (!version && next.model === 'qwen/qwen3.8-27b') next.model = '';
  // Long pages are read in parts since version 3, so the old one-request default moves up.
  if (version < 3 && Number(next.maxChars) === 12000) next.maxChars = 40000;
  // The backend moved from port 8000 (often taken by other apps) to 8001.
  if (version < 4 && /^https?:\/\/(localhost|127\.0\.0\.1):8000\/?$/.test(next.backendUrl || '')) {
    next.backendUrl = next.backendUrl.replace(':8000', ':8001');
  }
  if (version < 5 && OLD_MODELS[next.model]) next.model = OLD_MODELS[next.model];
  return next;
}

export function loadConfig() {
  const saved = loadJson(KEY);
  if (!saved) return DEFAULT_CONFIG;
  const config = { ...DEFAULT_CONFIG, ...migrate(saved) };
  // A hosted site has one backend and its own ceilings, whatever an earlier local session saved.
  return HOSTED ? { ...config, backendUrl: DEFAULT_BACKEND_URL, maxChars: limitChars(config.maxChars) } : config;
}

export const saveConfig = (config) => saveJson(KEY, { ...config, version: VERSION });
