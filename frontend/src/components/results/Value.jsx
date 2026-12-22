import { isEmpty, isUrl } from '../../lib/records.js';

/** One field's value. `format` is the column's number format, when it has one. */
export default function Value({ v, format }) {
  if (isEmpty(v)) return <span className="text-faint" title="No value on the page">—</span>;
  if (typeof v === 'boolean') return <span className={v ? 'text-ok' : 'text-pencil'}>{v ? 'yes' : 'no'}</span>;
  if (typeof v === 'number') return <span className="font-mono tabular-nums">{format ? format.format(v) : v}</span>;
  if (Array.isArray(v)) {
    const items = v.map((x) => (typeof x === 'object' ? JSON.stringify(x) : String(x)));
    return <span title={items.join(', ')}>{items.slice(0, 3).join(', ')}{items.length > 3 && <span className="text-faint"> +{items.length - 3}</span>}</span>;
  }
  if (typeof v === 'object') return <span className="font-mono text-xs text-muted">{JSON.stringify(v)}</span>;
  if (isUrl(v)) {
    const short = v.replace(/^https?:\/\/(www\.)?/, '');
    return (
      <a href={v} target="_blank" rel="noreferrer" title={v} onClick={(e) => e.stopPropagation()} className="link break-all">
        {short.length > 48 ? `${short.slice(0, 48)}…` : short}
      </a>
    );
  }
  return String(v);
}
