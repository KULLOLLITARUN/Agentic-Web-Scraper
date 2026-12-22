import { Check, Copy, Download, FileJson, FileSpreadsheet } from 'lucide-react';
import { useEffect, useState } from 'react';
import { downloadCsv, downloadJson, downloadXlsx } from '../../lib/export.js';

const COPY = { idle: 'Copy', done: 'Copied', failed: 'Couldn’t copy' };

/** Takes what is on screen: filtered, and in this order. */
export default function ExportButtons({ data }) {
  const [copy, setCopy] = useState('idle');
  useEffect(() => {
    if (copy === 'idle') return undefined;
    const t = setTimeout(() => setCopy('idle'), 1800);
    return () => clearTimeout(t);
  }, [copy]);

  const onCopy = async () => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(data, null, 2));
      setCopy('done');
    } catch {
      setCopy('failed'); // not allowed, or the page isn't on https or localhost
    }
  };

  return (
    <>
      <button type="button" onClick={() => downloadCsv(data)} className="btn-primary"><Download size={15} /> CSV</button>
      <button type="button" onClick={() => downloadXlsx(data)} className="btn-outline"><FileSpreadsheet size={15} /> Excel</button>
      <button type="button" onClick={() => downloadJson(data)} className="btn-outline"><FileJson size={15} /> JSON</button>
      <button type="button" onClick={onCopy} className="btn-outline" title="Copy as JSON">
        {copy === 'done' ? <Check size={15} className="text-ok" /> : <Copy size={15} />} <span aria-live="polite">{COPY[copy]}</span>
      </button>
    </>
  );
}
