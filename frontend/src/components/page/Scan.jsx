import { useEffect, useRef } from 'react';
import { motion, reducedMotion } from '../../lib/motion.js';

const TAKE_OVER = ['wheel', 'touchstart', 'pointerdown', 'keydown'];

/** The red line that reads down the page. The view follows it until the user scrolls. */
export default function Scan({ viewport }) {
  const ref = useRef(null);
  useEffect(() => {
    if (reducedMotion()) return undefined;
    const vp = viewport.current;
    let follow = true;
    const letGo = () => {
      follow = false;
    };
    for (const type of TAKE_OVER) vp.addEventListener(type, letGo, { passive: true });
    const anim = motion(ref.current, {
      top: ['0%', '100%'],
      duration: 3600,
      ease: 'inOutSine',
      loop: true,
      alternate: true,
      onUpdate: () => {
        if (follow && ref.current) vp.scrollTop = Math.max(0, ref.current.offsetTop - vp.clientHeight * 0.55);
      },
    });
    return () => {
      anim.pause();
      for (const type of TAKE_OVER) vp.removeEventListener(type, letGo);
    };
  }, [viewport]);
  return (
    <div ref={ref} className="absolute inset-x-0 top-6 h-0.5 bg-pencil pointer-events-none" aria-hidden="true">
      <div className="absolute inset-x-0 bottom-0.5 h-16 bg-gradient-to-t from-pencil/10 to-transparent" />
      <span className="absolute right-2 -top-[19px] px-1 rounded-xs bg-surface font-mono text-[11px] font-medium text-pencil">reading</span>
    </div>
  );
}
