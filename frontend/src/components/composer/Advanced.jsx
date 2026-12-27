import { CEILINGS, HOSTED } from '../../lib/hosted.js';
import ReadMode from './ReadMode.jsx';

function Toggle({ label, title, checked, onChange }) {
  return (
    <div className="option">
      <span title={title}>{label}</span>
      <button type="button" role="switch" aria-checked={checked} aria-label={label} onClick={() => onChange(!checked)}
        className={`relative w-9 h-5 rounded-full transition-colors shrink-0 ${checked ? 'bg-fg' : 'bg-line2'}`}>
        <span className={`absolute left-0.5 top-0.5 w-4 h-4 rounded-full bg-surface shadow-sm transition-transform duration-200 ease-[cubic-bezier(.3,1.5,.5,1)] ${checked ? 'translate-x-4' : ''}`} />
      </button>
    </div>
  );
}

function Slider({ label, title, value, min, max, disabled = false, format = String, onChange }) {
  return (
    <label className={`option ${disabled ? 'opacity-50' : ''}`}>
      <span title={title}>{label}</span>
      <input type="range" min={min} max={max} value={value} disabled={disabled} onChange={(e) => onChange(Number(e.target.value))} className="ml-auto w-24 accent-[rgb(var(--fg))]" />
      <span className="font-mono text-xs w-7 text-right">{format(value)}</span>
    </label>
  );
}

export default function Advanced({ options, setOption, selectorStatus }) {
  const set = (key) => (value) => setOption(key, value);
  return (
    <div className="pt-3.5 pb-1 grid sm:grid-cols-2 lg:grid-cols-3 gap-3 max-w-5xl">
      <label className="option">
        Retry attempts
        <select value={options.retries} onChange={(e) => setOption('retries', Number(e.target.value))} className="bg-surface font-mono text-[13px] rounded-sm">
          {[1, 2, 3, 5].filter((n) => !HOSTED || n <= CEILINGS.retries).map((n) => <option key={n} value={n}>{n}</option>)}
        </select>
      </label>
      <Toggle label="Auto-scroll" checked={options.scroll} onChange={set('scroll')} />
      <Slider label="Scrolls" min={1} max={HOSTED ? CEILINGS.maxScrolls : 20} value={options.maxScrolls} disabled={!options.scroll} onChange={set('maxScrolls')} />
      <Slider label="Press “Load more”" title="Lists that grow in place: press their 'Load more' / 'Show more' button" min={0} max={HOSTED ? CEILINGS.loadMore : 10}
        value={options.loadMore} format={(n) => (n ? `${n}×` : 'off')} onChange={set('loadMore')} />
      {!HOSTED && (
        <>
          <Toggle label="Show browser window" checked={!options.headless} onChange={(on) => setOption('headless', !on)} />
          <Toggle label="Stealth browser (Camoufox)" title="A stealth Firefox for sites that block the normal browser. Needs the optional Camoufox install (requirements-camoufox.txt); slower."
            checked={options.browser === 'camoufox'} onChange={(on) => setOption('browser', on ? 'camoufox' : 'chromium')} />
          <Toggle label="Open sites with a bad certificate" title="Read a site even when its security certificate is expired or can't be trusted. It may not be the real site, so use this only for sites you know."
            checked={options.allowBadCerts} onChange={set('allowBadCerts')} />
          <Toggle label="Fast later pages (no pictures)" title="Read pages after the first without the browser, when the site sends the same content that way. Much faster, but those pages have no picture, no marks and no open links. Needs the curl_cffi package."
            checked={Boolean(options.fastPages)} onChange={set('fastPages')} />
          <ReadMode options={options} setOption={setOption} status={selectorStatus} />
        </>
      )}
    </div>
  );
}
