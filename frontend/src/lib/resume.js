// Going on with a run that stopped early. Pure: no fetching, no React.
//
// A run is continued from its entry in the history (`base`), which holds its
// records and `resume`: where to go on and what was read before.

const STOP_NOTE = /^(Stopped after page|You stopped the run after page)/;
const MAX_KEPT = 100; // the most addresses the backend takes

/** Warnings without the ones that say the run stopped: no longer true once it goes on. */
export const withoutStopNotes = (warnings = []) => warnings.filter((w) => !STOP_NOTE.test(w));

/**
 * Where a stopped run can go on, or null: `{ page, url, visited, seen, counts }`.
 * `events` are the run's events so far, `base` the run it went on from, if any.
 */
export function resumePoint(events, maxPages, base = null) {
  const before = base?.resume;
  const done = events.filter((e) => e.type === 'page_done' && e.records);
  const last = done.at(-1);
  const page = (last?.page ?? (before ? before.page - 1 : 0)) + 1;
  if (page < 2 || page > maxPages) return null; // nothing finished yet, or nothing left to read
  const opened = events.filter((e) => e.type === 'step' && e.step === 'fetch');
  const current = opened.at(-1);
  let url = last ? last.next_url : before.url;
  if (current?.page === page) url = current.url; // the page it was on, which can be past a skipped repeat
  if (!url) return null;
  return {
    page,
    url,
    visited: [...new Set([...(before?.visited || []), ...opened.map((e) => e.url)])].filter((u) => u !== url).slice(-MAX_KEPT),
    seen: [...(before?.seen || []), ...done.map((e) => e.fingerprint).filter(Boolean)].slice(-MAX_KEPT),
    counts: [...(before?.counts || []), ...done.map((e) => e.items)],
  };
}

/** The request's part that tells the backend where to go on. */
export const continueFrom = ({ data, resume }) => ({ page: resume.page, items: data.length, visited: resume.visited, seen_pages: resume.seen });

/**
 * A note when the first new page has records the earlier pages had too: the list
 * moved on since. Says nothing when the earlier records repeat among themselves,
 * as then a repeat is normal.
 */
export function repeatNote(before, firstPage) {
  const old = before.map((r) => JSON.stringify(r));
  const known = new Set(old);
  if (!firstPage || known.size < old.length) return null;
  const again = firstPage.records.filter((r) => known.has(JSON.stringify(r))).length;
  if (!again) return null;
  return `Page ${firstPage.page}: ${again} of its ${firstPage.records.length} records were on the earlier pages too. The list has probably changed since the run stopped, so some records can be here twice and others missing.`;
}

/** The earlier part and the new part as one result. `events` are the new part's events. */
export function joinResults(base, result, events) {
  if (!base) return result;
  const note = repeatNote(base.data, events.find((e) => e.type === 'page_done' && e.records));
  const data = [...base.data, ...result.data];
  return {
    ...result,
    data,
    items: data.length,
    pages: base.pagesScraped + result.pages,
    elapsed: (Number(base.elapsed) + Number(result.elapsed)).toFixed(1),
    warnings: [...new Set([...withoutStopNotes(base.warnings), ...(note ? [note] : []), ...result.warnings])],
    selectorPages: [...(base.selectorPages || []), ...result.selectorPages],
  };
}
