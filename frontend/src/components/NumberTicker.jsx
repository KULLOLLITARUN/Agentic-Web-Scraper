import { useLayoutEffect, useRef } from 'react';
import { motion } from '../lib/motion.js';

const format = (v) => Math.round(v).toLocaleString();

/** Counts from the last value to `value` whenever it changes. */
export default function NumberTicker({ value }) {
  const ref = useRef(null);
  const shown = useRef({ v: 0 });
  useLayoutEffect(() => {
    const write = () => {
      if (ref.current) ref.current.textContent = format(shown.current.v);
    };
    const anim = motion(shown.current, { v: value, duration: 900, ease: 'outExpo', onUpdate: write, onComplete: write });
    return () => anim.pause();
  }, [value]);
  return <span ref={ref} className="tabular-nums">{format(value)}</span>;
}
