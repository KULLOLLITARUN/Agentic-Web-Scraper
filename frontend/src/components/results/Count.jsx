import { useEffect, useRef } from 'react';
import { motion } from '../../lib/motion.js';
import NumberTicker from '../NumberTicker.jsx';

/** How many records, large; underlined with the highlighter once the run is done. */
export default function Count({ value, word, underline = false }) {
  const pen = useRef(null);
  useEffect(() => {
    if (underline) motion(pen.current, { strokeDashoffset: [1, 0], duration: 700, delay: 250, ease: 'outQuad' });
  }, [underline]);
  return (
    <div className="flex items-end gap-3">
      <span className="relative inline-block font-serif text-[64px] md:text-[72px] leading-[.88]">
        <NumberTicker value={value} />
        {underline && (
          <svg viewBox="0 0 120 14" preserveAspectRatio="none" aria-hidden="true" className="absolute -left-1 -bottom-[11px] w-[calc(100%+8px)] h-3.5 overflow-visible">
            <path ref={pen} d="M2 9 C 30 3, 60 13, 118 5" pathLength="1" strokeDasharray="1" className="stroke-hl fill-none" strokeWidth="7" strokeLinecap="round" />
          </svg>
        )}
      </span>
      <span className="font-serif italic text-2xl md:text-[28px] text-muted pb-1">{word}</span>
    </div>
  );
}
