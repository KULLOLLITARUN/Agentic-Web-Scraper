import { useEffect, useRef } from 'react';
import { createTimeline, reducedMotion, stagger } from '../../lib/motion.js';
import { recordNo } from '../../lib/records.js';
import Sheet from './Sheet.jsx';

const TILES = [0, 1, 2, 3, 4, 5];
const bar = 'block h-[7px] rounded-xs bg-line';

/**
 * The start screen: a drawing of a page being read once, the way a real one
 * will be. The line passes, and each item it has read gets its mark and number.
 */
export default function PageSketch({ address }) {
  const root = useRef(null);

  useEffect(() => {
    if (reducedMotion()) return undefined; // the finished drawing, as it is
    const all = (name) => root.current.querySelectorAll(`[data-sketch=${name}]`);
    const read = createTimeline({ delay: 350, defaults: { ease: 'outQuart' } })
      .add(all('line'), { top: ['0%', '100%'], duration: 2100, ease: 'inOutSine' }, 0)
      .add(all('line'), { opacity: [1, 0], duration: 250, ease: 'linear' }, 2000)
      .add(all('mark'), { scaleX: [0, 1], duration: 480, delay: stagger(130) }, 850)
      .add(all('number'), { opacity: [0, 1], translateY: [5, 0], duration: 260, delay: stagger(130) }, 1080)
      .init(); // hide what is not drawn yet from the first frame
    return () => {
      read.revert();
    };
  }, []);

  return (
    <Sheet address={address || 'example.com'} footer="Your page shows up here, each record marked.">
      <div ref={root} role="img" aria-label="A drawing of a web page with six items, each marked with a highlighter and numbered"
        className="relative flex-1 min-h-[300px] p-5 md:p-8 flex flex-col gap-6 overflow-hidden">
        <div className="flex items-center gap-4">
          <span className={`${bar} w-24 bg-line2`} />
          <span className={`${bar} w-10 ml-auto`} />
          <span className={`${bar} w-10`} />
          <span className={`${bar} w-10`} />
        </div>
        <div className="flex-1 min-h-0 flex gap-6 md:gap-8">
          <div className="hidden sm:flex w-24 shrink-0 flex-col gap-3">
            {[70, 90, 60, 80, 55, 75, 65].map((w) => <span key={w} className={bar} style={{ width: `${w}%` }} />)}
          </div>
          <div className="flex-1 grid grid-cols-3 grid-rows-2 gap-x-5 gap-y-7 md:gap-x-7 md:gap-y-8">
            {TILES.map((i) => (
              <div key={i} className="relative flex flex-col gap-2.5 min-h-0">
                <span className="flex-1 min-h-0 rounded-xs bg-subtle border border-line" />
                <span className={`${bar} bg-line2`} style={{ width: `${[86, 64, 92, 72, 88, 60][i]}%` }} />
                <span className={`${bar} w-2/5`} />
                <span data-sketch="mark" style={{ rotate: `${((i % 3) - 1) * 0.5}deg` }}
                  className="absolute -inset-x-2 -inset-y-1.5 origin-left rounded-[3px_10px_4px_12px] border-b-[3px] border-hl bg-hl/45 mix-blend-multiply dark:mix-blend-normal dark:bg-hl/20" />
                <span data-sketch="number" className="absolute -left-3.5 -top-3.5 bg-fg text-bg font-mono text-[11px] font-medium px-1.5 rounded-xs">{recordNo(i)}</span>
              </div>
            ))}
          </div>
        </div>
        <span data-sketch="line" className="absolute inset-x-0 top-0 h-0.5 bg-pencil opacity-0" />
      </div>
    </Sheet>
  );
}
