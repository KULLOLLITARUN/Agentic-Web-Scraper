import { Plus, X } from 'lucide-react';
import { TYPES } from '../../lib/schema.js';

const cell = 'w-full border border-line rounded-sm bg-bg px-2 py-1 text-[13px] transition-colors focus:border-fg';
const td = 'px-2 py-1.5 border-b border-line';

/** Exact fields: a name, a type to check and a note for the model. */
export default function FieldsTable({ fields, onChange }) {
  const update = (i, patch) => onChange(fields.map((f, j) => (j === i ? { ...f, ...patch } : f)));
  return (
    <div className="relative overflow-x-auto pt-3.5 pb-1">
      <table className="w-full max-w-3xl min-w-[560px] text-sm bg-surface border border-line rounded-md border-separate border-spacing-0">
        <thead>
          <tr className="text-left text-xs text-faint">
            <th className={`font-medium ${td}`}>field</th>
            <th className={`font-medium ${td}`}>type</th>
            <th className={`font-medium ${td}`}>note for the model</th>
            <th className="border-b border-line"><span className="sr-only">remove</span></th>
          </tr>
        </thead>
        <tbody>
          {fields.map((f, i) => (
            // Fields have no id of their own and are only added at the end.
            <tr key={i}>
              <td className={`w-44 ${td}`}>
                <input value={f.name} onChange={(e) => update(i, { name: e.target.value.replace(/\s+/g, '_') })} aria-label={`Name of field ${i + 1}`} className={`${cell} font-mono`} />
              </td>
              <td className={`w-40 ${td}`}>
                <select value={f.type} onChange={(e) => update(i, { type: e.target.value })} aria-label={`Type of ${f.name || `field ${i + 1}`}`} className={cell}>
                  {TYPES.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
                </select>
              </td>
              <td className={td}>
                <input value={f.note} onChange={(e) => update(i, { note: e.target.value })} placeholder="optional" aria-label={`Note for ${f.name || `field ${i + 1}`}`} className={`${cell} placeholder:text-faint`} />
              </td>
              <td className="px-1 border-b border-line">
                <button type="button" onClick={() => onChange(fields.filter((_, j) => j !== i))} className="w-7 h-7 grid place-items-center rounded-sm text-faint hover:text-fg" aria-label={`Remove ${f.name || `field ${i + 1}`}`}>
                  <X size={14} />
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1">
        <button type="button" onClick={() => onChange([...fields, { name: '', type: 'string', note: '' }])} className="inline-flex items-center gap-1 text-[13px] font-medium rounded-sm">
          <Plus size={14} /> Add field
        </button>
        <span className="text-xs text-faint">Each record is checked against these types; mismatches are asked again.</span>
      </div>
    </div>
  );
}
