import { useEffect, useMemo, useState } from 'react';
import { columnsOf, fillRate, toRows } from '../../lib/export.js';
import { fieldLabel, itemUrl, numberFormats, recordNo, titleKey } from '../../lib/records.js';
import { view as arrange } from '../../lib/view.js';
import Segmented from '../Segmented.jsx';
import Count from './Count.jsx';
import ExportButtons from './ExportButtons.jsx';
import Notes from './Notes.jsx';
import { Cards, NOT_MARKED, Table } from './Records.jsx';

const LAYOUTS = [{ id: 'cards', text: 'Cards' }, { id: 'table', text: 'Table' }, { id: 'json', text: 'JSON' }];
const MANY = 20; // more records than this start as a table
const control = 'h-8 bg-surface border border-line2 rounded-md text-[13px] transition-colors hover:border-fg focus:border-fg';

const canHover = () => window.matchMedia('(hover: hover)').matches;

const Stat = ({ value, children }) => <span><b className="font-mono font-medium text-fg">{value}</b> {children}</span>;

function Stats({ state, hint }) {
  const { result, retries, fallbackModel } = state;
  const fill = fillRate(result.data);
  const direct = result.selectorPages.length;
  return (
    <div className="shrink-0 flex flex-wrap gap-x-4 gap-y-1 mt-4 mb-3 text-[13px] text-muted">
      <Stat value={result.pages}>{result.pages === 1 ? 'page' : 'pages'}</Stat>
      <Stat value={`${result.elapsed}s`} />
      {direct > 0 && (direct === result.pages ? <span>read without the model</span> : <Stat value={direct}>of {result.pages} pages read without the model</Stat>)}
      {fill != null && <Stat value={`${Math.round(fill * 100)}%`}>of fields filled</Stat>}
      {retries > 0 && <Stat value={retries}>asked again</Stat>}
      {fallbackModel && <span className="text-warn">backup model used</span>}
      <span className="basis-full text-xs text-faint" aria-live="polite">{hint}</span>
    </div>
  );
}

function Sort({ cols, sort, onSort, numeric }) {
  const words = numeric ? ['low → high', 'high → low'] : ['A → Z', 'Z → A'];
  return (
    <>
      <label className="inline-flex items-center gap-1.5 text-xs text-muted">
        sort
        <select value={sort?.key || ''} onChange={(e) => onSort(e.target.value ? { key: e.target.value, dir: sort?.dir || 1 } : null)} className={`${control} px-1.5 max-w-[130px]`}>
          <option value="">page order</option>
          {cols.map((c) => <option key={c} value={c}>{fieldLabel(c)}</option>)}
        </select>
      </label>
      {sort && (
        <button type="button" onClick={() => onSort({ ...sort, dir: -sort.dir })} className={`${control} px-2.5 font-mono text-xs`} title="Reverse the order">
          {words[sort.dir === 1 ? 0 : 1]}
        </button>
      )}
    </>
  );
}

/** A finished run: the count, the exports, and every record as cards, a table or JSON. */
export default function Results({ state, onRerun, onOpenSettings, focus, onFocus, onPick }) {
  const { result, marks, request } = state;
  const { rows, cols, titleCol, formats } = useMemo(() => {
    const all = toRows(result.data);
    const names = columnsOf(all);
    return { rows: all, cols: names, titleCol: titleKey(names, all), formats: numberFormats(all, names) };
  }, [result]);
  const placed = useMemo(() => new Map(Object.values(marks).flat().map((box) => [box.i, box])), [marks]);

  const [layout, setLayout] = useState(rows.length > MANY ? 'table' : 'cards');
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState(null); // { key, dir: 1 | -1 }, or null for page order
  const [missed, setMissed] = useState(null); // a picked record that has no mark
  useEffect(() => {
    if (missed == null) return undefined;
    const t = setTimeout(() => setMissed(null), 2600);
    return () => clearTimeout(t);
  }, [missed]);

  const words = query.trim();
  const shown = useMemo(() => arrange(rows, words, sort), [rows, words, sort]);
  const data = words || sort ? shown.map((entry) => entry.row) : result.data;

  // Hover (with a mouse) or press: show where a record is on the page, or say it isn't marked.
  const link = (i) => {
    if (!placed.has(i)) return { onClick: () => { onFocus(null); setMissed(i); } };
    const hover = canHover() && { onMouseEnter: () => onFocus(i), onMouseLeave: () => onFocus(null) };
    return { ...hover, onClick: () => { setMissed(null); onPick(i); } };
  };

  let hint = /\(\w/.test(request?.schema) ? 'Checked against your fields.' : 'Columns chosen from your description.';
  if (placed.size) hint = canHover() ? 'Point at a record to find it on the page.' : 'Tap a record to see it on the page.';
  if (missed != null) hint = <span className="text-pencil">No. {recordNo(missed)} {NOT_MARKED}.</span>;

  const list = { entries: shown, cols, formats, focus, missed, link, urlOf: (row, i) => itemUrl(row, placed.get(i)?.href) };

  return (
    <div className="md:h-full md:min-h-0 md:flex md:flex-col">
      <div className="shrink-0 flex flex-wrap items-end justify-between gap-x-4 gap-y-4">
        <Count value={result.items} word={result.items === 1 ? 'record' : 'records'} underline />
        {rows.length > 0 && <div className="hidden md:flex gap-1.5"><ExportButtons data={data} /></div>}
      </div>
      <Stats state={state} hint={hint} />
      <Notes result={result} onRerun={onRerun} onOpenSettings={onOpenSettings} />

      <div className="shrink-0 flex flex-wrap items-center gap-2 mb-2.5">
        <Segmented label="Show the records as" options={LAYOUTS} value={layout} onChange={setLayout} />
        {rows.length > 1 && cols.length > 0 && (
          <>
            <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Filter records…" aria-label="Filter records"
              className={`${control} flex-1 min-w-[130px] px-2.5 placeholder:text-faint`} />
            <Sort cols={cols} sort={sort} onSort={setSort} numeric={Boolean(formats[sort?.key])} />
            {words && <span className="font-mono text-xs text-faint" role="status">{shown.length} of {rows.length}</span>}
          </>
        )}
      </div>

      <div className={`overflow-auto overscroll-contain md:flex-1 md:min-h-[160px] ${layout === 'cards' ? '' : 'border border-line rounded bg-surface'}`}>
        {words && !shown.length ? (
          <p className="m-0 px-4 py-8 text-center text-sm text-muted">
            Nothing matches “{words}”. <button type="button" onClick={() => setQuery('')} className="link">Clear the filter</button>
          </p>
        ) : layout === 'json' ? (
          <pre className="m-0 p-3 font-mono text-xs leading-relaxed">{JSON.stringify(data, null, 2)}</pre>
        ) : layout === 'table' ? (
          <Table {...list} sort={sort} onSort={setSort} />
        ) : (
          <Cards {...list} titleCol={titleCol} />
        )}
      </div>

      {rows.length > 0 && (
        <div className="md:hidden fixed inset-x-0 bottom-0 z-20 flex gap-2 px-4 pt-2.5 pb-[calc(10px+env(safe-area-inset-bottom))] bg-bg border-t border-line [&>button]:flex-1 [&>button]:h-11 [&>button]:px-2 [&_svg]:hidden sm:[&_svg]:block">
          <ExportButtons data={data} />
        </div>
      )}
    </div>
  );
}
