import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { CEILINGS, HOSTED } from '../../lib/hosted.js';
import { buildRequest } from '../../lib/request.js';
import Fold from '../Fold.jsx';
import Advanced from './Advanced.jsx';
import FieldsTable from './FieldsTable.jsx';

const PAGE_CHOICES = [1, 2, 3, 5, 10].filter((n) => !HOSTED || n <= CEILINGS.maxPages);

/** A one-line text box that grows when the words need more lines. */
function GrowingText({ value, onChange, className, ...props }) {
  const ref = useRef(null);
  useLayoutEffect(() => {
    const el = ref.current;
    const fit = () => {
      el.style.height = 'auto';
      el.style.height = `${el.scrollHeight + el.offsetHeight - el.clientHeight}px`;
    };
    fit();
    let width = el.offsetWidth;
    const watch = new ResizeObserver(() => {
      if (el.offsetWidth === width) return;
      width = el.offsetWidth;
      fit();
    });
    watch.observe(el);
    return () => watch.disconnect();
  }, [value]);
  return (
    <textarea {...props} ref={ref} rows={1} value={value} className={`${className} resize-none overflow-hidden`}
      onKeyDown={(e) => e.key === 'Enter' && e.preventDefault()}
      onChange={(e) => onChange(e.target.value.replace(/\s*\n\s*/g, ' '))} />
  );
}

function Pill({ label, value, onChange, disabled = false, children }) {
  return (
    <label className={`inline-flex items-center gap-1.5 h-8 pl-3 pr-2 rounded-full border border-line2 bg-surface text-[13px] text-muted whitespace-nowrap focus-within:border-fg ${disabled ? 'opacity-50' : ''}`}>
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled} className="bg-surface font-semibold text-fg rounded-sm">
        {children}
      </select>
    </label>
  );
}

/** The request as a sentence: From [page] get [what]. `sweep` changes when an example fills it in. */
export default function Composer({ form, onChange, sweep, selectorStatus, running, onRun, onStop, onSave }) {
  const { url, what, fields, useFields, options } = form;
  const [advanced, setAdvanced] = useState(false);
  const [saveNote, setSaveNote] = useState(null); // 'saved' | 'exists', shown for a moment
  useEffect(() => {
    if (!saveNote) return undefined;
    const t = setTimeout(() => setSaveNote(null), 2400);
    return () => clearTimeout(t);
  }, [saveNote]);

  const setOption = (key, value) => onChange({ options: { ...options, [key]: value } });
  const canRun = Boolean(url.trim() && buildRequest(form));
  const onKeyDown = (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && canRun && !running) {
      e.preventDefault();
      onRun();
    }
  };
  const swept = sweep ? 'swept' : '';

  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- a shortcut for the whole form
    <section aria-label="What to scrape" className="shrink-0 px-4 md:px-7 pt-4 md:pt-5 pb-3.5 md:pb-4 border-b border-line" onKeyDown={onKeyDown}>
      <div className="font-serif text-[26px] md:text-[34px] leading-8 md:leading-10 flex flex-wrap items-start gap-x-2 md:gap-x-3 gap-y-1">
        <label className="contents">
          <span>From</span>
          <input key={`url${sweep}`} value={url} onChange={(e) => onChange({ url: e.target.value })} disabled={running} title={url}
            aria-label="Page URL" inputMode="url" autoCapitalize="none" autoCorrect="off" spellCheck={false} placeholder="example.com/products"
            className={`blank ${swept} font-mono text-[17px] md:text-[21px] basis-full md:basis-auto md:w-[340px] md:max-w-[44%] md:[field-sizing:content] md:[@supports(field-sizing:content)]:w-auto md:min-w-[270px]`} />
        </label>
        <label className="contents">
          <span>get</span>
          <GrowingText key={`what${sweep}`} value={what} onChange={(value) => onChange({ what: value })} disabled={running}
            id="words" aria-label="What to extract" placeholder="every product with its name and price"
            className={`blank ${swept} font-sans text-[17px] md:text-[21px] basis-full md:basis-[340px] md:grow`} />
        </label>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2">
        <Pill label="as a" value={options.expectList ? 'list' : 'one'} onChange={(v) => setOption('expectList', v === 'list')} disabled={running}>
          <option value="list">list</option>
          <option value="one">single record</option>
        </Pill>
        <Pill label="pages" value={options.maxPages} onChange={(v) => setOption('maxPages', Number(v))} disabled={running || !options.expectList}>
          {PAGE_CHOICES.map((n) => <option key={n} value={n}>{n === 1 ? 'just this one' : `up to ${n}`}</option>)}
        </Pill>
        <button type="button" onClick={() => onChange({ useFields: !useFields })} aria-expanded={useFields} aria-controls="exact-fields" className="link text-[13px] whitespace-nowrap">
          {useFields ? 'use words only' : 'define exact fields'}
        </button>
        <button type="button" onClick={() => setAdvanced(!advanced)} aria-expanded={advanced} aria-controls="advanced" className="link text-[13px]">
          {advanced ? 'hide advanced' : 'advanced'}
        </button>
        <button type="button" onClick={() => setSaveNote(onSave())} disabled={!canRun} className="link text-[13px] disabled:opacity-40">save request</button>
        <span role="status" className="text-[13px] text-muted">{saveNote && (saveNote === 'saved' ? '✓ saved, find it under Runs' : 'already saved')}</span>
        {running ? (
          <button type="button" onClick={onStop} className="order-last md:order-none w-full md:w-auto md:ml-auto h-12 md:h-11 px-6 rounded-lg border-[1.5px] border-pencil text-pencil font-semibold hover:bg-pencil/10 transition-colors">
            Stop
          </button>
        ) : (
          <button type="button" id="run" onClick={onRun} disabled={!canRun}
            className="order-last md:order-none w-full md:w-auto md:ml-auto h-12 md:h-11 px-6 rounded-lg bg-fg text-bg font-semibold inline-flex items-center justify-center gap-2.5 shadow-[0_2px_0_rgba(0,0,0,.28)] hover:bg-fg/90 active:translate-y-px active:shadow-none disabled:opacity-40 transition-[background-color,translate,box-shadow]">
            Run scrape <kbd className="hidden md:inline font-mono text-[11px] font-normal opacity-70">Ctrl ↵</kbd>
          </button>
        )}
      </div>

      <Fold open={useFields} id="exact-fields"><FieldsTable fields={fields} onChange={(next) => onChange({ fields: next })} /></Fold>
      <Fold open={advanced} id="advanced"><Advanced options={options} setOption={setOption} selectorStatus={selectorStatus} /></Fold>
    </section>
  );
}
