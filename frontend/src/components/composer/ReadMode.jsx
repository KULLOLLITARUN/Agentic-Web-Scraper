import Segmented from '../Segmented.jsx';

const MODES = [
  { id: 'model', text: 'Model', about: 'The model reads every page.' },
  { id: 'hybrid', text: 'Hybrid', about: 'The model reads page 1 and saves selectors for this site; the next pages are read with them, without the model.' },
  { id: 'selectors', text: 'Saved selectors only', about: 'No model at all: pages are read with selectors saved by an earlier Hybrid run, with the same fields.' },
];
const TONE = { ok: ['text-ok', '✓ '], warn: ['text-warn', '! '], plain: ['text-faint', ''] };

/** What is known about saved selectors for this site and request: [tone, words], or null. */
function selectorNote(mode, status) {
  if (mode === 'model' || !status || status.state === 'idle') return null;
  if (status.state === 'error') return ['warn', "Couldn't check for saved selectors. Is the backend running?"];
  if (!status.info) return ['plain', 'Checking for saved selectors…'];
  const { saved, fields, learned_from: learned, pages_read: read } = status.info;
  const only = mode === 'selectors';
  if (!saved) {
    return only
      ? ['warn', 'Nothing saved for this site and request yet. Run Hybrid once, with the same fields, to save them.']
      : ['plain', 'Nothing saved yet for this site and request; this run saves them.'];
  }
  const what = `${fields.length} ${fields.length === 1 ? 'field' : 'fields'}, learned from ${learned} records, ${read} ${read === 1 ? 'page' : 'pages'} read so far`;
  return ['ok', only ? `Saved for this site and request: ${what}.` : `Already saved for this site and request (${what}), so page 1 can be read without the model too.`];
}

export default function ReadMode({ options, setOption, status }) {
  const list = options.expectList;
  const mode = list ? options.readMode : 'model';
  const note = selectorNote(mode, status);
  return (
    <div className="sm:col-span-2 lg:col-span-3 bg-surface border border-line rounded-md px-3 py-2.5">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <span className="text-[13px]">How pages are read</span>
        <Segmented kind="radio" label="How pages are read" value={mode} onChange={(id) => setOption('readMode', id)}
          options={MODES.map(({ id, text }) => (list || id === 'model' ? { id, text } : { id, text, disabled: true, title: 'Needs a list of records' }))} />
      </div>
      <p className="m-0 mt-1.5 text-xs text-muted max-w-3xl">{MODES.find((m) => m.id === mode).about}</p>
      {note && <p role="status" className={`m-0 mt-1 text-xs max-w-3xl ${TONE[note[0]][0]}`}>{TONE[note[0]][1]}{note[1]}</p>}
    </div>
  );
}
