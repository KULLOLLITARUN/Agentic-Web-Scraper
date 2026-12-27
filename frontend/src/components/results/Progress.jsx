import { useEffect, useState } from 'react';
import { STEPS } from '../../lib/scrapeState.js';
import Count from './Count.jsx';
import LiveRecords from './LiveRecords.jsx';

const NAMES = { fetch: 'Load the page', distill: 'Clean the text', infer: 'Extract records', validate: 'Check fields' };

function Elapsed({ since }) {
  const [now, setNow] = useState(since);
  useEffect(() => {
    const t = setInterval(() => setNow(performance.now()), 100);
    return () => clearInterval(t);
  }, []);
  return <span className="font-mono text-sm text-muted tabular-nums">{(Math.max(0, now - since) / 1000).toFixed(1)}s</span>;
}

function Dot({ number, state }) {
  if (state === 'done') return <span className="w-6 h-6 rounded-full grid place-items-center font-mono text-[11px] bg-fg text-bg">✓</span>;
  if (state === 'todo') return <span className="w-6 h-6 rounded-full grid place-items-center font-mono text-[11px] border border-line2 text-faint">{number}</span>;
  return (
    <span className="relative w-6 h-6 rounded-full grid place-items-center font-mono text-[11px] text-pencil">
      <span className="absolute inset-0 rounded-full border-2 border-pencil/25 border-t-pencil animate-spin" />
      {number}
    </span>
  );
}

function PageTile({ n, page }) {
  if (!page) return <div className="rounded-sm border border-dashed border-line2 px-2.5 py-2 text-faint font-mono">page {n}</div>;
  const live = page.status === 'running';
  const skipped = [page.viaSelectors && 'model', page.viaFast && 'browser'].filter(Boolean).join(' or ');
  return (
    <div className={`rounded-sm border bg-surface px-2.5 py-2 transition-colors ${live ? 'border-pencil' : 'border-line'}`}>
      <div className="flex justify-between">
        <span className="font-mono">page {n}</span>
        <span className={live ? 'text-pencil' : 'text-ok'}>{live ? 'reading' : `${page.records} ✓`}</span>
      </div>
      {skipped && <div className="text-muted mt-0.5">read without the {skipped}</div>}
    </div>
  );
}

/** A run in progress: the count, the four steps and, for more than one page, each page and the records so far. */
export default function Progress({ state, ...marking }) {
  const { step, current, pages, retries, request, total, queued, startedAt } = state;
  const index = STEPS.indexOf(step);
  const listing = request.maxPages > 1 && state.records.length > 0; // the steps then make room for the records
  const page = pages.find((p) => p.n === current.page) || {};
  const detail = {
    fetch: page.html ? `${(page.html / 1024).toFixed(1)} KB of HTML` : page.viaFast ? 'without the browser' : `opening in ${(state.browser || request.browser) === 'camoufox' ? 'Camoufox' : 'Chromium'}`,
    distill: page.text ? `${page.text.toLocaleString()} characters left` : '',
    infer: [current.parts && `part ${current.part} of ${current.parts}`, current.attempt > 1 && `attempt ${current.attempt}`].filter(Boolean).join(', '),
    validate: retries ? `${retries} asked again` : '',
  };
  return (
    <div className="md:h-full md:min-h-0 md:overflow-auto md:flex md:flex-col">
      {queued != null && <p role="status" className="m-0 mb-2 text-sm text-muted">Waiting for a free slot: {queued} in line.</p>}
      <div className="flex items-end justify-between gap-3">
        <Count value={total} word="so far" />
        <Elapsed since={startedAt} />
      </div>
      <ol className={`m-0 p-0 list-none shrink-0 ${listing ? 'mt-5 mb-1 grid grid-cols-2 lg:grid-cols-4 gap-x-3 gap-y-2 text-[13px]' : 'mt-6'}`}>
        {STEPS.map((s, i) => {
          const at = i < index ? 'done' : i === index ? 'live' : 'todo';
          return (
            <li key={s} aria-current={at === 'live' ? 'step' : undefined} className={`flex ${listing ? 'gap-2' : 'gap-3'}`}>
              <div className="flex flex-col items-center">
                <Dot number={i + 1} state={at} />
                {!listing && i < STEPS.length - 1 && (
                  <span className="relative w-px flex-1 my-1 bg-line2">
                    <span className={`absolute inset-0 bg-fg origin-top transition-transform duration-300 ease-out ${at === 'done' ? '' : 'scale-y-0'}`} />
                  </span>
                )}
              </div>
              <div className={`min-w-0 ${listing ? 'min-h-[38px] pt-0.5' : 'pb-4 min-h-[52px]'}`}>
                <div className={`font-medium transition-colors ${at === 'todo' ? 'text-faint' : ''}`}>{NAMES[s]}</div>
                {at !== 'todo' && detail[s] && <div className="text-xs text-muted">{detail[s]}</div>}
              </div>
            </li>
          );
        })}
      </ol>
      {request.maxPages > 1 && (
        <div className="mt-2 shrink-0 max-h-36 overflow-auto grid grid-cols-2 sm:grid-cols-3 gap-2 text-xs">
          {Array.from({ length: request.maxPages }, (_, i) => <PageTile key={i} n={i + 1} page={pages.find((p) => p.n === i + 1)} />)}
        </div>
      )}
      {listing && <LiveRecords records={state.records} marks={state.marks} links={state.links} {...marking} />}
    </div>
  );
}
