import { groupNotes } from '../../lib/notes.js';

function Note({ title, where, details = [], children }) {
  return (
    <div className="border-l-[3px] border-pencil bg-pencil/[.07] px-3 py-2 text-[13px] rounded-r">
      <span className="font-serif italic text-[17px] leading-none text-pencil mr-1">note:</span>
      <b className="font-semibold">{title}</b>{where && ` on ${where}`}. {children}
      {details.length > 0 && (
        <details className="mt-0.5 text-xs text-muted">
          <summary className="cursor-pointer w-fit rounded-xs hover:text-fg">what was reported</summary>
          <ul className="m-0 mt-1 pl-4 list-disc space-y-0.5">{[...new Set(details)].map((d) => <li key={d}>{d}</li>)}</ul>
        </details>
      )}
    </div>
  );
}

/** What went less than perfectly, one note per kind of problem. */
export default function Notes({ result, onRerun, onContinue, onOpenSettings }) {
  const notes = groupNotes(result.warnings);
  if (!notes.length && !result.selectorNotice) return null;
  return (
    <div className="shrink-0 space-y-2 mb-3 md:max-h-40 md:overflow-auto">
      {notes.map((n) => (
        <Note key={n.id} title={n.title} where={n.where} details={n.details}>
          {n.summary}{' '}
          {n.action === 'rerun' && <button type="button" onClick={onRerun} className="link">Run again</button>}
          {n.action === 'continue' && result.resume && <button type="button" onClick={onContinue} className="link">Continue from page {result.resume.page}</button>}
          {n.action === 'settings' && <button type="button" onClick={onOpenSettings} className="link">Raise the limit</button>}
        </Note>
      ))}
      {result.selectorNotice && (
        <Note title="Selectors weren't saved" where="this request">
          {result.selectorNotice}. A selector can only read what the page shows as it is. A yes/no, or a number worked out from a word, needs the model, so ask for the text or number as written.
        </Note>
      )}
    </div>
  );
}
