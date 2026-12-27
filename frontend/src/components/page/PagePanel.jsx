import { useEffect, useRef, useState } from 'react';
import { scrollBehavior } from '../../lib/motion.js';
import Mark from './Mark.jsx';
import PageSketch from './PageSketch.jsx';
import Scan from './Scan.jsx';
import Sheet from './Sheet.jsx';

const READING_STEPS = ['distill', 'infer', 'validate'];

function Opening({ url }) {
  return (
    <div className="h-full min-h-[320px] grid place-items-center p-8 text-center">
      <div className="w-full max-w-sm space-y-3">
        <div className="font-mono text-xs text-muted truncate">opening {url}</div>
        {[80, 64, 72, 48].map((w, i) => (
          <div key={w} className="h-2.5 rounded-sm bg-subtle animate-pulse mx-auto" style={{ width: `${w}%`, animationDelay: `${i * 120}ms` }} />
        ))}
      </div>
    </div>
  );
}

/** The page as the browser saw it, with a mark on every record found. */
function Page({ state, focus, flash, onFocus, onPick }) {
  const { status, step, shots, marks, pages, current, request, ticker } = state;
  const viewport = useRef(null);
  const [picked, setPicked] = useState(null); // the page the user chose; null follows the run
  const running = status === 'running';
  const live = current.page || 1;
  const taken = Object.keys(shots).map(Number).toSorted((a, b) => a - b);

  // A record picked in the results is shown on its own page.
  const focusPage = focus == null ? null : Number(Object.keys(marks).find((n) => marks[n].some((b) => b.i === focus))) || null;
  const [lastFocusPage, setLastFocusPage] = useState(null);
  const [before, setBefore] = useState(null); // what was picked before a record was
  if (focusPage !== lastFocusPage) {
    setLastFocusPage(focusPage);
    if (focusPage && !lastFocusPage) setBefore(picked);
    if (focusPage) setPicked(focusPage);
    else if (running) setPicked(before); // let go of the record: follow the run again
  }

  const shown = picked ?? (running ? live : taken[0] ?? live);
  const shot = shots[shown];
  const page = pages.find((p) => p.n === shown);
  const address = page?.url || request.url;
  const reading = running && shown === live && READING_STEPS.includes(step);

  useEffect(() => {
    const box = marks[shown]?.find((b) => b.i === focus);
    if (!box || !viewport.current) return;
    const y = box.y * (viewport.current.clientWidth / shot.width); // the picture is scaled to the panel's width
    viewport.current.scrollTo({ top: Math.max(0, y - 40), behavior: scrollBehavior() });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when the picked record changes
  }, [focus, shown]);

  // Back to the top for another page, and when reading stops.
  useEffect(() => {
    if (!reading && focus == null) viewport.current?.scrollTo({ top: 0, behavior: scrollBehavior() });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- letting go of a record leaves the view where it is
  }, [shown, reading]);

  const tools = taken.length > 1 && (
    <span className="flex gap-0.5">
      {taken.map((n) => (
        <button key={n} type="button" onClick={() => setPicked(n)} aria-label={`Page ${n}`} aria-pressed={n === shown}
          className={`font-mono text-[11px] px-2 py-0.5 rounded-xs transition-colors ${n === shown ? 'bg-fg text-bg' : 'text-faint hover:text-fg'}`}>
          p{n}
        </button>
      ))}
    </span>
  );

  return (
    <Sheet address={address} tools={tools} footer={ticker}>
      <div ref={viewport} className={`relative overflow-auto overscroll-contain md:flex-1 md:min-h-0 ${shot || running ? 'h-[64vh] md:h-auto' : 'h-48 md:h-auto'}`}>
        {shot ? (
          <div key={shown} className="relative w-full" style={{ aspectRatio: `${shot.width} / ${shot.height}` }}>
            <img src={shot.image} alt={`The page as it was loaded (page ${shown})`} className="develop block w-full h-full dark:brightness-[.93]" />
            {marks[shown]?.map((box, order) => (
              <Mark key={box.i} box={box} order={order} shot={shot} focused={focus === box.i} flash={flash.i === box.i ? flash.n : 0} onFocus={onFocus} onPick={onPick} />
            ))}
            {reading && <Scan viewport={viewport} />}
          </div>
        ) : page?.viaFast ? (
          <div className="h-full grid place-items-center p-8 text-center text-sm text-muted">Page {shown} is read without the browser, so there is no picture of it.</div>
        ) : running ? (
          <Opening url={address} />
        ) : (
          <div className="h-full grid place-items-center p-8 text-center text-sm text-muted">No picture of this page.</div>
        )}
      </div>
    </Sheet>
  );
}

export default function PagePanel({ state, address, ...marking }) {
  return state.request ? <Page key={state.id} state={state} {...marking} /> : <PageSketch address={address} />;
}
