import { ArrowUpRight } from 'lucide-react';
import { Fragment } from 'react';
import { fieldLabel, recordNo } from '../../lib/records.js';
import { nextSort } from '../../lib/view.js';
import Value from './Value.jsx';

export const NOT_MARKED = 'isn’t marked on the page picture';
const CARD_FIELDS = 5;

/** A record's number: the button that shows it on the page (a press anywhere on its row does too). */
function RecordNo({ i, prefix = '' }) {
  return <button type="button" aria-label={`Show record ${recordNo(i)} on the page`} className="font-mono text-faint rounded-xs">{prefix}{recordNo(i)}</button>;
}

function OpenLink({ url, i }) {
  return (
    <a href={url} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()} title={`Open ${url}`} aria-label={`Open the page of record ${recordNo(i)}`}
      className="inline-grid place-items-center w-5 h-5 rounded-xs text-faint hover:text-fg hover:bg-subtle transition-colors">
      <ArrowUpRight size={14} />
    </a>
  );
}

export function Cards({ entries, cols, titleCol, formats, focus, missed, link, urlOf }) {
  const others = cols.filter((c) => c !== titleCol);
  const hidden = others.length - CARD_FIELDS;
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-1 lg:grid-cols-2 gap-2 p-px">
      {entries.map(({ row, i }, order) => (
        // eslint-disable-next-line jsx-a11y/click-events-have-key-events, jsx-a11y/no-noninteractive-element-interactions -- the number inside is the button
        <article key={i} data-record={i} {...link(i)} style={{ '--i': order }}
          className={`record-card rise bg-surface border rounded-sm px-3 pt-2 pb-2.5 transition-colors cursor-pointer ${focus === i ? 'border-fg bg-hl/10' : 'border-line hover:border-fg'}`}>
          <div className="flex items-center justify-between gap-2 text-xs h-6">
            <RecordNo i={i} prefix="No. " />
            {urlOf(row, i) && <OpenLink url={urlOf(row, i)} i={i} />}
          </div>
          <div className="font-semibold text-sm leading-snug line-clamp-2 mb-1.5"><Value v={titleCol ? row?.[titleCol] : row} format={formats[titleCol]} /></div>
          <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-xs">
            {others.slice(0, CARD_FIELDS).map((c) => (
              <Fragment key={c}>
                <dt className="text-faint">{fieldLabel(c)}</dt>
                <dd className="m-0 text-right truncate"><Value v={row?.[c]} format={formats[c]} /></dd>
              </Fragment>
            ))}
          </dl>
          {hidden > 0 && <div className="mt-1 text-xs text-faint">{hidden} more in the table</div>}
          {missed === i && <div role="status" className="mt-2 text-xs text-pencil">This record {NOT_MARKED}.</div>}
        </article>
      ))}
    </div>
  );
}

const th = 'sticky top-0 z-10 bg-surface font-medium text-xs text-faint px-2.5 py-2 border-b border-fg whitespace-nowrap';
const td = 'px-2.5 py-2 border-b border-line align-top';
const ARROW = { 1: '↑', '-1': '↓' };

/** Without `onSort` the headings are plain text. */
export function Table({ entries, cols, formats, sort, onSort, focus, missed, link, urlOf }) {
  return (
    <table className="w-full text-[13px] bg-surface border-separate border-spacing-0">
      <thead>
        <tr>
          <th className={`${th} text-left`}>No.</th>
          {cols.map((c) => {
            const dir = sort?.key === c ? sort.dir : 0;
            return (
              <th key={c} aria-sort={dir ? (dir === 1 ? 'ascending' : 'descending') : onSort && 'none'} className={`${th} ${formats[c] ? 'text-right' : 'text-left'}`}>
                {onSort ? (
                  <button type="button" onClick={() => onSort(nextSort(sort, c))} className={`rounded-xs transition-colors hover:text-fg ${dir ? 'text-fg' : ''}`} title="Sort by this column">
                    {fieldLabel(c)}{dir !== 0 && <span className="font-mono"> {ARROW[dir]}</span>}
                  </button>
                ) : fieldLabel(c)}
              </th>
            );
          })}
        </tr>
      </thead>
      <tbody>
        {entries.map(({ row, i }, order) => (
          <tr key={i} data-record={i} {...link(i)} style={{ '--i': order }}
            className={`rise cursor-pointer transition-colors ${focus === i ? 'bg-hl/30 dark:bg-hl/15' : missed === i ? 'bg-pencil/[.07]' : 'hover:bg-subtle'}`}>
            <td className={`${td} whitespace-nowrap`}>
              <span className="inline-flex items-center gap-1 h-5"><RecordNo i={i} />{urlOf(row, i) && <OpenLink url={urlOf(row, i)} i={i} />}</span>
            </td>
            {cols.map((c) => (
              <td key={c} className={`${td} max-w-[320px] ${formats[c] ? 'text-right' : ''}`}><Value v={row?.[c]} format={formats[c]} /></td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
