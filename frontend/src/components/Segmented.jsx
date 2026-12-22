import { useLayoutEffect, useRef, useState } from 'react';

const STEP = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 };

/**
 * A row of joined buttons with one chosen; the ink block slides to it.
 * `kind` says what it is to a screen reader: tabs that switch a view, or
 * radio buttons that set an option. Arrow keys move the choice, as in both.
 */
export default function Segmented({ label, options, value, onChange, kind = 'tab', fill = false }) {
  const root = useRef(null);
  const [thumb, setThumb] = useState(null);

  useLayoutEffect(() => {
    const place = () => {
      const on = root.current?.querySelector('[data-on=true]');
      if (on) setThumb({ width: on.offsetWidth, transform: `translateX(${on.offsetLeft}px)` });
    };
    place();
    const watch = new ResizeObserver(place); // the labels change width: fonts load, counts grow
    for (const el of root.current.children) watch.observe(el);
    return () => watch.disconnect();
  }, [value, options.length]);

  const onKeyDown = (e) => {
    if (!STEP[e.key]) return;
    e.preventDefault();
    const usable = options.filter((o) => !o.disabled);
    const next = usable[(usable.findIndex((o) => o.id === value) + STEP[e.key] + usable.length) % usable.length];
    onChange(next.id);
    root.current.querySelector(`[data-id="${next.id}"]`)?.focus();
  };

  return (
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions -- its role is set on the same line
    <div ref={root} role={kind === 'tab' ? 'tablist' : 'radiogroup'} aria-label={label} onKeyDown={onKeyDown}
      className={`relative ${fill ? 'flex w-full' : 'inline-flex'} border border-line2 rounded-md bg-surface overflow-hidden shrink-0`}>
      {thumb && <span aria-hidden="true" style={thumb} className="absolute inset-y-0 left-0 bg-fg transition-[transform,width] duration-200 ease-out" />}
      {options.map(({ id, text, disabled, title }) => {
        const on = id === value;
        return (
          <button key={id} type="button" role={kind} data-id={id} data-on={on} disabled={disabled} title={title}
            {...{ [kind === 'tab' ? 'aria-selected' : 'aria-checked']: on }} tabIndex={on ? 0 : -1} onClick={() => onChange(id)}
            className={`relative px-3 transition-colors duration-200 focus-visible:outline-offset-[-4px] disabled:opacity-40 disabled:cursor-not-allowed ${fill ? 'flex-1 py-2 text-[13px]' : 'h-8 text-xs'} ${
              on ? 'text-bg focus-visible:outline-bg' : 'text-muted hover:text-fg'}`}>
            {text}
          </button>
        );
      })}
    </div>
  );
}
