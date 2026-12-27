import { useCallback, useReducer, useRef } from 'react';
import { DEFAULT_BACKEND_URL } from './backend.js';
import { isKeyMissing, seconds } from './hosted.js';
import { readNdjson } from './ndjson.js';
import { continueFrom, joinResults, resumePoint } from './resume.js';
import { STEPS, initial, linksOf, partialResult, reducer } from './scrapeState.js';

/** The error to show for a response that isn't a stream of events. */
async function refusal(response, base) {
  if (response.status === 404) {
    return new Error(`The backend at ${base} has no /scrape/stream endpoint, so it is running older code. Restart the backend to pick up the latest version.`);
  }
  const { detail } = await response.json().catch(() => ({}));
  let message = `Server returned HTTP ${response.status}`;
  if (typeof detail === 'string') message = detail;
  else if (Array.isArray(detail)) message = detail.map((d) => d.msg || d.message || JSON.stringify(d)).join('; ');
  const wait = Number.parseInt(response.headers.get('Retry-After'), 10);
  // The server's own words usually say when to come back; make sure the number is there.
  if ((response.status === 429 || response.status === 503) && wait > 0 && !/\d/.test(message)) {
    message = `${message} Try again in ${seconds(wait)}.`;
  }
  return Object.assign(new Error(message), { code: isKeyMissing(response.status, message) ? 'key' : null });
}

const toBody = (params, maxPages, base) => ({
  url: base ? base.resume.url : params.url,
  schema_description: params.schema,
  max_retries: params.retries,
  expect_list: params.expectList,
  scroll: params.scroll,
  max_scrolls: params.maxScrolls,
  load_more: params.loadMore,
  max_pages: maxPages,
  headless: params.headless,
  browser: params.browser,
  allow_bad_certs: Boolean(params.allowBadCerts),
  fast_pages: Boolean(params.fastPages),
  read_mode: params.expectList ? params.readMode : 'model',
  model: params.model || null,
  api_key: params.apiKey || null,
  max_chars: params.maxChars || null,
  screenshots: true,
  ...(base && { continue_from: continueFrom(base) }),
});

const toResult = (event) => ({
  data: event.data,
  items: event.items_count,
  pages: event.pages_scraped ?? 1,
  elapsed: String(event.elapsed_seconds),
  warnings: event.warnings || [],
  selectorPages: event.selector_pages || [],
  selectorNotice: event.selector_notice || null,
});

/**
 * Runs scrapes against the backend's /scrape/stream endpoint and keeps the
 * live state the UI shows (see scrapeState.js).
 */
export function useScrape() {
  const [state, dispatch] = useReducer(reducer, initial);
  const abortRef = useRef(null);

  /** `base`: an earlier run (its history entry) that stopped early, to go on with. */
  const run = useCallback(async (params, { base = null, onDone, onError } = {}) => {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const maxPages = params.expectList ? params.maxPages : 1;
    const startedAt = performance.now();
    const events = [];
    let step = 'fetch';
    const finish = (result) => {
      dispatch({ type: 'done', result });
      onDone?.({ ...result, links: { ...base?.links, ...linksOf(events, result.items) } });
    };
    /** Keep what the finished pages gave when the run ends early; false when there is nothing to keep. */
    const keepFinished = (why) => {
      const elapsed = (performance.now() - startedAt) / 1000;
      const before = base?.pagesScraped || 0;
      let result = partialResult(events, elapsed, (pages) => why(before + pages));
      // A continued run that got no further still has what the first part gave.
      if (!result && base) result = { data: [], pages: 0, elapsed, warnings: [why(before)], selectorPages: [], selectorNotice: null, stopped: true };
      if (!result) return false;
      finish({ ...joinResults(base, result, events), resume: resumePoint(events, maxPages, base) });
      return true;
    };
    dispatch({
      type: 'start',
      base,
      now: startedAt,
      request: { url: params.url, schema: params.schema, maxPages, browser: params.browser },
    });

    try {
      const server = (params.backendUrl || DEFAULT_BACKEND_URL).replace(/\/$/, '');
      const response = await fetch(`${server}/scrape/stream`, {
        method: 'POST',
        signal: controller.signal,
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(toBody(params, maxPages, base)),
      });
      if (!response.ok) throw await refusal(response, server);

      let final = null;
      for await (const event of readNdjson(response)) {
        if (event.type === 'result' || event.type === 'error') {
          final = event;
          continue;
        }
        if (event.type === 'step' && event.step !== 'done') step = event.step;
        events.push(event);
        dispatch({ type: 'event', event });
      }

      if (!final) throw new Error('Lost connection to the backend before the scrape finished.');
      if (final.type === 'error') {
        step = final.step;
        throw new Error(final.message || 'Scrape failed.');
      }
      const resume = final.stopped_at ? resumePoint(events, maxPages, base) : null;
      finish({ ...joinResults(base, toResult(final), events), stopped: Boolean(resume), resume });
    } catch (err) {
      if (err.name === 'AbortError') {
        // Closing the stream also stops the scrape on the backend. A run stopped
        // because a new one started must not touch the new one's state.
        if (abortRef.current !== controller) return;
        if (!keepFinished((pages) => `You stopped the run after page ${pages}, so later pages weren't read.`)) dispatch({ type: 'cancel' });
        return;
      }
      if (keepFinished((pages) => `Stopped after page ${pages}: ${err.message || 'the scrape failed'}`)) return;
      dispatch({
        type: 'error',
        now: performance.now(),
        message: err.message || 'Scrape failed.',
        code: err.code,
        step: STEPS.includes(step) ? step : 'fetch',
      });
      onError?.(err);
    }
  }, []);

  const cancel = useCallback(() => abortRef.current?.abort(), []);

  /** Show a saved run's results. */
  const load = useCallback((entry) => {
    abortRef.current?.abort();
    abortRef.current = null;
    const pages = entry.pagesScraped || 1;
    const warnings = entry.warnings || [];
    dispatch({
      type: 'load',
      state: {
        status: 'done',
        step: 'done',
        request: { url: entry.url, schema: entry.schema, maxPages: pages },
        total: entry.itemsCount,
        warnings,
        links: entry.links || {},
        result: { data: entry.data, items: entry.itemsCount, pages, elapsed: entry.elapsed, warnings, selectorPages: entry.selectorPages || [], selectorNotice: null, resume: entry.resume || null },
        ticker: `Saved run from ${entry.timestamp}. Pictures of the page aren't kept.`,
      },
    });
  }, []);

  /** Back to the start screen; a run in progress is stopped. */
  const reset = useCallback(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    dispatch({ type: 'load', state: {} });
  }, []);

  return { state, run, cancel, load, reset };
}
