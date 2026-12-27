// A hosted build (VITE_PUBLIC=1) talks to a public server. That server makes
// every visitor bring their own AI key and caps the work per request.
// A local build leaves all of this off and behaves as before.
export const HOSTED = import.meta.env?.VITE_PUBLIC === '1';

// Where a visitor can get a key. Optional; no link is shown when unset.
export const KEY_LINK = import.meta.env?.VITE_KEY_LINK || '';

// The server's ceilings (api/limits.py). Going over gives a 400.
export const CEILINGS = { maxPages: 3, maxScrolls: 8, retries: 3, loadMore: 3, maxChars: 60000 };

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

/** Options as the hosted server accepts them; local builds pass through. */
export function limitOptions(o) {
  if (!HOSTED) return o;
  return {
    ...o,
    retries: clamp(Number(o.retries) || 1, 1, CEILINGS.retries),
    maxScrolls: clamp(Number(o.maxScrolls) || 1, 1, CEILINGS.maxScrolls),
    loadMore: clamp(Number(o.loadMore) || 0, 0, CEILINGS.loadMore),
    maxPages: clamp(Number(o.maxPages) || 1, 1, CEILINGS.maxPages),
    headless: true,
    browser: 'chromium',
    readMode: 'model',
    allowBadCerts: false,
    fastPages: false,
  };
}

export const limitChars = (n) => (HOSTED ? Math.min(Number(n) || CEILINGS.maxChars, CEILINGS.maxChars) : n);

/** Words for a wait: "20 seconds", "1 second". */
export const seconds = (n) => `${n} ${n === 1 ? 'second' : 'seconds'}`;

/** Does a server answer mean "bring your own key"? */
export const isKeyMissing = (status, message) => status === 400 && /AI service key/i.test(message || '');
