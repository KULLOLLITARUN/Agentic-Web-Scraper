import { ChevronRight, Clock, Play, Rows3, Trash2, X } from 'lucide-react';
import { useState } from 'react';
import { shortUrl } from '../../lib/request.js';
import Segmented from '../Segmented.jsx';
import Modal from './Modal.jsx';

const Empty = ({ children }) => <p className="m-0 text-center py-14 px-6 text-sm text-muted">{children}</p>;

function Saved({ saved, onRun, onEdit, onDelete }) {
  if (!saved.length) return <Empty>Nothing saved yet. Use “save request” under the form to keep one here.</Empty>;
  return (
    <ul className="p-2 m-0 list-none">
      {saved.map((s, i) => (
        <li key={s.id} style={{ '--i': i }} className="rise px-3 py-3 rounded-sm hover:bg-subtle flex items-center gap-3">
          <div className="min-w-0 flex-1">
            <div className="text-sm font-medium truncate">{s.what || 'typed fields'}</div>
            <div className="font-mono text-xs text-faint truncate mt-0.5">{shortUrl(s.url)}</div>
          </div>
          <button type="button" onClick={() => onEdit(s)} className="btn-ghost text-xs">Edit</button>
          <button type="button" onClick={() => onRun(s)} className="btn-outline text-xs"><Play size={13} /> Run</button>
          <button type="button" onClick={() => onDelete(s.id)} aria-label={`Delete saved request ${s.what}`} className="w-7 h-7 grid place-items-center rounded-sm text-faint hover:text-pencil">
            <X size={15} />
          </button>
        </li>
      ))}
    </ul>
  );
}

function Runs({ history, onSelect }) {
  if (!history.length) return <Empty>No runs yet.</Empty>;
  return (
    <ul className="p-2 m-0 list-none">
      {history.map((run, i) => (
        <li key={run.id} style={{ '--i': i }} className="rise">
          <button type="button" onClick={() => onSelect(run)} className="w-full text-left px-3 py-3 rounded-sm hover:bg-subtle focus-visible:outline-offset-[-2px] flex items-center gap-3 group transition-colors">
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-medium truncate">{shortUrl(run.url)}</span>
              <span className="block text-xs text-muted truncate mt-0.5">{run.schema}</span>
              <span className="flex items-center gap-3 mt-1.5 text-xs text-faint">
                <span className="flex items-center gap-1"><Rows3 size={12} /> {run.itemsCount || 0} records</span>
                <span className="flex items-center gap-1"><Clock size={12} /> {run.elapsed}s</span>
                <span className="truncate">{run.timestamp}</span>
                {run.resume && <span className="text-pencil whitespace-nowrap">stopped after page {run.resume.page - 1}</span>}
              </span>
            </span>
            <ChevronRight size={16} className="text-faint group-hover:text-fg group-hover:translate-x-0.5 transition" />
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Clearing can't be undone, so it asks once more, in place. */
function ClearAll({ count, onClear }) {
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return (
      <button type="button" onClick={() => setAsking(true)} className="btn-ghost text-pencil hover:text-pencil hover:bg-pencil/10">
        <Trash2 size={14} /> Clear all
      </button>
    );
  }
  return (
    <span className="flex items-center gap-2 text-[13px]">
      Delete {count === 1 ? 'this run' : `all ${count} runs`}?
      <button type="button" onClick={() => { setAsking(false); onClear(); }} className="btn-outline h-8 px-3 text-pencil border-pencil hover:border-pencil hover:bg-pencil/10">Delete</button>
      {/* eslint-disable-next-line jsx-a11y/no-autofocus -- the button that was pressed is gone, so focus goes to the safe answer */}
      <button type="button" autoFocus onClick={() => setAsking(false)} className="btn-outline h-8 px-3">Keep</button>
    </span>
  );
}

export default function HistoryModal({ isOpen, onClose, history, onSelectRun, onClearHistory, saved, onRunSaved, onEditSaved, onDeleteSaved }) {
  const [tab, setTab] = useState('runs');
  const runs = tab === 'runs';
  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title={runs ? 'Run history' : 'Saved requests'}
      subtitle={runs ? 'The last 25 runs, saved in this browser. Click one to reload its results.' : 'Kept in this browser. Run one again in one click.'}
      width="max-w-xl"
      footer={
        <>
          <Segmented label="What to show" value={tab} onChange={setTab}
            options={[{ id: 'runs', text: `Runs ${history.length}` }, { id: 'saved', text: `Saved ${saved.length}` }]} />
          {runs && history.length > 0 && <ClearAll key={String(isOpen)} count={history.length} onClear={onClearHistory} />}
        </>
      }
    >
      {runs ? <Runs history={history} onSelect={onSelectRun} /> : <Saved saved={saved} onRun={onRunSaved} onEdit={onEditSaved} onDelete={onDeleteSaved} />}
    </Modal>
  );
}
