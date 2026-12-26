import { useMemo } from 'react';
import { columnsOf } from '../../lib/export.js';
import { itemUrl, numberFormats } from '../../lib/records.js';
import { useRecordLinks } from '../../lib/useRecordLinks.js';
import { Table } from './Records.jsx';

/** The records of the pages read so far, while the run goes on. */
export default function LiveRecords({ records, marks, focus, onFocus, onPick }) {
  const { placed, missed, link } = useRecordLinks({ marks, onFocus, onPick });
  const { entries, cols, formats } = useMemo(() => {
    const names = columnsOf(records);
    return { entries: records.map((row, i) => ({ row, i })), cols: names, formats: numberFormats(records, names) };
  }, [records]);
  return (
    <section aria-label="Records so far" className="mt-4 md:grow md:basis-0 md:min-h-[220px] flex flex-col">
      <p className="m-0 mb-2 text-xs text-faint">From the pages read so far. Sorting and exports come when the run ends.</p>
      <div className="overflow-auto overscroll-contain max-h-[60vh] md:max-h-none md:min-h-0 border border-line rounded-sm bg-surface">
        <Table entries={entries} cols={cols} formats={formats} focus={focus} missed={missed} link={link} urlOf={(row, i) => itemUrl(row, placed.get(i)?.href)} />
      </div>
    </section>
  );
}
