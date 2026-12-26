import { PRESETS } from '../../lib/presets.js';
import { formFromPreset, siteOf } from '../../lib/request.js';

function Choice({ title, note, chosen, order, onClick }) {
  return (
    <button type="button" onClick={onClick} aria-pressed={chosen} style={{ '--i': order }}
      className={`rise group text-left bg-surface border rounded-sm px-3.5 py-3 transition-colors ${chosen ? 'border-fg' : 'border-line hover:border-fg'}`}>
      <span className="block font-semibold text-sm leading-snug">{title}</span>
      <span className="block mt-1 font-mono text-xs text-faint">{note}</span>
    </button>
  );
}

function Group({ title, children }) {
  return (
    <section>
      <h3 className="m-0 mb-3 font-serif font-normal text-[28px] md:text-[34px] leading-tight">{title}</h3>
      <div className="grid sm:grid-cols-2 gap-2">{children}</div>
    </section>
  );
}

/** Before the first run: requests kept earlier, and examples to fill the form with. */
export default function StartPanel({ form, saved, onRunSaved, onPickExample }) {
  return (
    <div className="space-y-8 md:overflow-auto md:min-h-0 p-1 -m-1">
      {saved.length > 0 && (
        <Group title="Your saved requests">
          {saved.slice(0, 6).map((s, i) => <Choice key={s.id} order={i} title={s.what || 'typed fields'} note={`${siteOf(s.url)} · run ▸`} onClick={() => onRunSaved(s)} />)}
        </Group>
      )}
      <Group title="Start from an example">
        {PRESETS.map((p, i) => {
          const { url, what } = formFromPreset(p);
          return <Choice key={p.name} order={i} title={p.what} note={siteOf(p.url)} chosen={form.url === url && form.what === what} onClick={() => onPickExample(p)} />;
        })}
      </Group>
    </div>
  );
}
