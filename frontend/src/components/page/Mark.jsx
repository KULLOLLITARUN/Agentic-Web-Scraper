import { useEffect, useRef } from 'react';
import { motion } from '../../lib/motion.js';
import { recordNo } from '../../lib/records.js';

const share = (v, total) => `${(v / total) * 100}%`;

/** One record's highlighter mark, drawn in like a pen stroke, in reading order. */
export default function Mark({ box, order, shot, focused, flash, onFocus, onPick }) {
  const stroke = useRef(null);
  const number = useRef(null);

  useEffect(() => {
    const delay = 150 + Math.min(order * 45, 1200);
    const drawn = [
      motion(stroke.current, { scaleX: [0, 1], duration: 420, delay, ease: 'outQuart' }),
      motion(number.current, { opacity: [0, 1], duration: 200, delay: delay + 160, ease: 'linear' }),
    ];
    return () => drawn.forEach((a) => a.revert());
  }, [order]);

  // Clicked in the results: blink once the panel has scrolled to it.
  useEffect(() => {
    if (flash) motion(stroke.current, { opacity: [1, 0.2, 1, 0.2, 1], duration: 900, delay: 350, ease: 'linear' });
  }, [flash]);

  const left = share(box.x - 4, shot.width);
  const top = share(box.y - 3, shot.height);
  return (
    <>
      <button
        ref={stroke}
        type="button"
        onMouseEnter={() => onFocus(box.i)}
        onMouseLeave={() => onFocus(null)}
        onClick={() => onPick(box.i)}
        aria-label={`Record ${recordNo(box.i)}: show it in the results`}
        style={{ left, top, width: share(box.w + 8, shot.width), height: share(box.h + 6, shot.height), rotate: `${((box.i % 3) - 1) * 0.4}deg` }}
        className={`absolute origin-left rounded-[3px_10px_4px_12px] border-b-[3px] border-hl transition-[background-color,box-shadow] duration-200 mix-blend-multiply dark:mix-blend-normal ${
          focused ? 'bg-hl/90 dark:bg-hl/45 shadow-[0_0_0_2px_rgb(var(--fg))]' : 'bg-hl/50 dark:bg-hl/25'
        }`}
      />
      <span ref={number} style={{ left, top }} className="absolute -ml-1.5 -mt-[11px] pointer-events-none bg-fg text-bg font-mono text-[11px] font-medium px-1.5 rounded-xs">
        {recordNo(box.i)}
      </span>
    </>
  );
}
