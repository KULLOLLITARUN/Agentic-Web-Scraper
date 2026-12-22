// Movement. Simple state changes (dialogs, switches, tabs) are CSS transitions
// in index.css; anime.js runs what needs a script: the reading line, numbers
// that count, the pen stroke and the sketch on the start screen.

import { animate } from 'animejs/animation';
import { createTimeline } from 'animejs/timeline';
import { stagger } from 'animejs/utils';
import { flushSync } from 'react-dom';

export const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

/** `animate`, but at once for people who asked for less movement. */
export const motion = (targets, params) =>
  animate(targets, reducedMotion() ? { ...params, duration: 0, delay: 0, loop: false, alternate: false } : params);

export const scrollBehavior = () => (reducedMotion() ? 'auto' : 'smooth');

export { createTimeline, stagger };

/** Change the theme with a marker-like wipe where the browser can (see index.css). */
export function wipe(change) {
  if (!document.startViewTransition || reducedMotion()) {
    change();
    return;
  }
  const root = document.documentElement;
  root.classList.add('wiping');
  document.startViewTransition(() => flushSync(change)).finished.finally(() => root.classList.remove('wiping'));
}
