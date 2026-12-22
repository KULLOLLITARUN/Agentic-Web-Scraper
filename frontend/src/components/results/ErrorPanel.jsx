import { errorHeading, suggestions } from '../../lib/advice.js';

/** A run that stopped: what failed, why, and what to try. */
export default function ErrorPanel({ error, onEdit, onRetry }) {
  const tips = suggestions(error);
  return (
    <div role="alert" className="rise border border-pencil rounded-md bg-surface px-5 py-5">
      <div className="font-mono text-xs text-pencil">stopped after {error.elapsed.toFixed(1)}s</div>
      <h3 className="m-0 font-serif font-normal text-[30px] leading-tight my-1.5">{errorHeading(error)}</h3>
      <p className="m-0 text-sm break-words">{error.message}</p>
      {tips.length > 0 && (
        <ul className="m-0 list-disc pl-5 text-sm text-muted mt-3 space-y-1">{tips.map((t) => <li key={t}>{t}</li>)}</ul>
      )}
      <div className="flex gap-2 mt-4">
        <button type="button" onClick={onRetry} className="btn-primary">Try again</button>
        <button type="button" onClick={onEdit} className="btn-outline">Edit the request</button>
      </div>
    </div>
  );
}
