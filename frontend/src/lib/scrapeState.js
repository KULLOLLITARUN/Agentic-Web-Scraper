// The live state of a run, built from the events the backend streams
// (see /scrape/stream in api/main.py). Pure: no fetching, no React.

import { withoutStopNotes } from './resume.js';

export const STEPS = ['fetch', 'distill', 'infer', 'validate'];

export const initial = {
  id: 0, // changes with every run or loaded result, so the panels can start fresh
  status: 'idle', // idle | running | done | error
  step: null,
  startedAt: null, // performance.now() when the run started
  request: null, // { url, schema, maxPages, browser }
  browser: null, // the browser the backend changed to when a site blocked the first one
  pages: [], // { n, url, status, records, html, text, viaSelectors, viaFast }
  current: {}, // { page, part, parts, attempt }
  total: 0, // records found so far
  records: [], // the records of the pages finished so far
  retries: 0,
  fallbackModel: false,
  warnings: [],
  ticker: '', // the latest thing that happened, in words
  shots: {}, // page number -> { image, width, height }
  marks: {}, // page number -> [{ i, x, y, w, h, href }]: where each record is on that page's screenshot
  links: {}, // record index -> the address of its own page
  queued: null, // place in line on a busy public server, else null
  result: null, // { data, items, pages, elapsed, warnings, selectorPages, selectorNotice, resume }
  error: null, // { message, step, elapsed, code }
};

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const percent = (share) => `${Math.round(share * 100)}%`;
const updatePage = (pages, n, patch) => pages.map((p) => (p.n === n ? { ...p, ...patch } : p));
const finishPages = (pages) => pages.map((p) => (p.status === 'running' ? { ...p, status: 'done' } : p));

const pathOf = (url) => {
  try {
    const { pathname, search } = new URL(url);
    return pathname + search;
  } catch {
    return url;
  }
};

/** `{ record index: address }` from one event: the marks of a page, or the links of one without a picture. */
const linksIn = (e) => Object.fromEntries((e.boxes || e.links || []).filter((l) => l.href).map((l) => [l.i, l.href]));

/** The links a run's events gave, for its first `count` records (a page may have been cut short after them). */
export const linksOf = (events, count) => Object.fromEntries(
  events.filter((e) => e.type === 'highlights' || e.type === 'links').flatMap((e) => Object.entries(linksIn(e))).filter(([i]) => Number(i) < count),
);

/** What each step changes. */
const onStep = {
  fetch(state, e) {
    const n = e.page || 1;
    const page = { n, url: e.url || state.request.url, status: 'running', records: 0, html: 0, text: 0, partText: {}, viaFast: Boolean(e.fast) };
    return {
      // A page that repeated an earlier one is fetched again under the same number.
      pages: [...finishPages(state.pages).filter((p) => p.n !== n), page],
      current: { page: n },
      ticker: n > 1 ? `Following the next link: ${pathOf(e.url)}` : state.ticker,
    };
  },
  distill(state, e) {
    const page = state.current.page || 1;
    return {
      pages: updatePage(state.pages, page, { html: e.html_chars }),
      ticker: `Page ${page} loaded, ${(e.html_chars / 1024).toFixed(1)} KB of HTML`,
    };
  },
  infer(state, e) {
    const page = state.current.page || 1;
    const partText = { ...state.pages.find((p) => p.n === page)?.partText, [e.part || 1]: e.text_chars };
    const text = Object.values(partText).reduce((a, b) => a + b, 0);
    const where = e.parts ? `part ${e.part} of ${e.parts}, ` : '';
    const again = e.attempt > 1 ? `, attempt ${e.attempt} of ${e.max_attempts}` : '';
    return {
      pages: updatePage(state.pages, page, { partText, text }),
      current: { page, part: e.part || null, parts: e.parts || null, attempt: e.attempt },
      ticker: `Extracting ${where}${e.text_chars.toLocaleString()} characters of text${again}`,
    };
  },
};

/** What each other event changes. An event without an entry here changes nothing. */
const onEvent = {
  step: (state, e) => ({
    queued: null,
    step: e.step === 'done' ? state.step : e.step,
    ...onStep[e.step]?.(state, e),
  }),
  queued: (_, e) => ({ queued: e.position, ticker: `Waiting for a free slot, ${e.position} in line` }),
  loaded_more: (_, e) => ({ ticker: `Pressed “Load more” ${plural(e.presses, 'time')} on page ${e.page}` }),
  cache_hit: () => ({ ticker: 'Same text and fields as an earlier run: reusing that answer' }),
  screenshot: (state, e) => ({ shots: { ...state.shots, [e.page]: { image: e.image, width: e.width, height: e.height } } }),
  highlights: (state, e) => ({ marks: { ...state.marks, [e.page]: e.boxes }, links: { ...state.links, ...linksIn(e) } }),
  links: (state, e) => ({ links: { ...state.links, ...linksIn(e) } }),
  browser_switched: (_, e) => ({
    browser: e.browser,
    ticker: e.again ? 'Still blocked: trying the stealth browser once more' : 'The site blocked the normal browser: trying the stealth one (Camoufox)',
  }),
  fast_pages_on: () => ({ ticker: 'This page looks the same without the browser, so later pages are read without it' }),
  fast_page_failed: (_, e) => ({ ticker: `Page ${e.page} goes back to the browser: ${e.reason}` }),
  retry: (state, e) => ({ retries: state.retries + 1, ticker: `Attempt ${e.attempt} didn't match your fields: ${e.error}` }),
  part_done(state, e) {
    const page = state.current.page || 1;
    const before = state.pages.filter((p) => p.n !== page).reduce((sum, p) => sum + p.records, 0);
    const total = before + e.total_items;
    return {
      total,
      pages: updatePage(state.pages, page, { records: e.total_items }),
      ticker: e.stopped ? `No records in part ${e.part}: the list has ended` : `Part ${e.part} of ${e.parts}: ${plural(e.items, 'new record')}, ${total} in total`,
    };
  },
  page_done: (state, e) => ({
    total: e.total_items,
    records: e.records ? [...state.records, ...e.records] : state.records,
    pages: updatePage(state.pages, e.page, { records: e.items, status: 'done' }),
    ticker: `Page ${e.page}: ${plural(e.items, 'record')}`,
  }),
  page_skipped: (_, e) => ({ ticker: `${pathOf(e.url)} repeats an earlier page: skipped` }),
  selectors_used: (state, e) => ({
    pages: updatePage(state.pages, e.page, { viaSelectors: true }),
    ticker: `Page ${e.page} read with saved selectors, ${plural(e.items, 'record')}, no model call`,
  }),
  selectors_not_saved: (_, e) => ({ ticker: `Selectors not saved: ${e.reason}` }),
  selectors_rejected: (_, e) => ({ ticker: `Page ${e.page}: saved selectors don't fit (${e.reason}), so the model reads it` }),
  selectors_rolled_back: (_, e) => ({ ticker: `Page ${e.page}: went back to the earlier selectors` }),
  selectors_check: (_, e) => ({ ticker: `Page ${e.page}: checking the saved selectors against the model` }),
  selectors_checked: (_, e) => ({ ticker: `Page ${e.page}: selectors agree with the model on ${percent(e.agreement)} of values` }),
  selectors_drift: (_, e) => ({ ticker: `Page ${e.page}: selectors agree with the model on only ${percent(e.agreement)} of values, so they are learned again` }),
  warning: (state, e) => ({
    warnings: [...state.warnings, e.message],
    fallbackModel: state.fallbackModel || /backup model answered/.test(e.message),
    ticker: e.message,
  }),
};

/**
 * The result of a run that ended early, made from the pages it finished (`events`
 * are the run's events so far), or null when no page was. `why(pages)` words the note.
 */
export function partialResult(events, elapsed, why) {
  const finished = events.filter((e) => e.type === 'page_done' && e.records);
  const data = finished.flatMap((e) => e.records);
  if (!data.length) return null;
  const pages = finished.length;
  return {
    data,
    items: data.length,
    pages,
    elapsed: elapsed.toFixed(1),
    warnings: [...events.filter((e) => e.type === 'warning').map((e) => e.message), why(pages)],
    selectorPages: events.filter((e) => e.type === 'selectors_used' && finished.some((p) => p.page === e.page)).map((e) => e.page),
    selectorNotice: null,
    stopped: true,
  };
}

/** What a run that goes on from an earlier one starts with: that run's pages, records and pictures. */
function continued(state, base) {
  const { page, counts } = base.resume;
  const known = (n) => state.pages.find((p) => p.n === n && p.status === 'done');
  return {
    pages: counts.map((records, i) => known(i + 1) || { n: i + 1, url: null, status: 'done', records, html: 0, text: 0, partText: {} }),
    current: { page },
    records: base.data,
    total: base.data.length,
    shots: state.shots,
    marks: state.marks,
    links: base.links || {},
    warnings: withoutStopNotes(base.warnings),
    fallbackModel: state.fallbackModel,
    ticker: `Going on from page ${page}`,
  };
}

export function reducer(state, action) {
  switch (action.type) {
    case 'start':
      return {
        ...initial,
        id: state.id + 1,
        status: 'running',
        step: 'fetch',
        startedAt: action.now,
        request: action.request,
        ticker: `Opening ${action.request.url}`,
        ...(action.base && continued(state, action.base)),
      };

    case 'event': {
      const { event } = action;
      const handle = onEvent[event.type];
      return handle ? { ...state, ...handle(state, event) } : state;
    }

    case 'done': {
      const { result } = action;
      const from = result.pages > 1 ? ` from ${result.pages} pages` : '';
      return {
        ...state,
        status: 'done',
        step: 'done',
        pages: finishPages(state.pages),
        total: result.items,
        warnings: result.warnings,
        result,
        ticker: `${result.stopped ? 'Stopped' : 'Done'}: ${plural(result.items, 'record')}${from} in ${result.elapsed}s`,
      };
    }

    case 'error':
      return {
        ...state,
        status: 'error',
        error: { message: action.message, step: action.step, code: action.code || null, elapsed: (action.now - state.startedAt) / 1000 },
        ticker: action.message,
      };

    case 'cancel':
      return { ...state, status: 'idle', queued: null, ticker: 'Stopped' };

    case 'load':
      return { ...initial, id: state.id + 1, ...action.state };

    default:
      return state;
  }
}
