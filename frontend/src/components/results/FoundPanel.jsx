import ErrorPanel from './ErrorPanel.jsx';
import Progress from './Progress.jsx';
import Results from './Results.jsx';
import StartPanel from './StartPanel.jsx';

/** The right side: where to start, the run's progress, what failed, or the records. */
export default function FoundPanel({ state, form, saved, onRunSaved, onPickExample, onEdit, onRerun, onContinue, onOpenSettings, ...marking }) {
  if (state.status === 'running') return <Progress state={state} {...marking} />;
  if (state.status === 'error') return <ErrorPanel error={state.error} onEdit={onEdit} onRetry={onRerun} />;
  if (state.result) return <Results key={state.id} state={state} onRerun={onRerun} onContinue={onContinue} onOpenSettings={onOpenSettings} {...marking} />;
  return <StartPanel form={form} saved={saved} onRunSaved={onRunSaved} onPickExample={onPickExample} />;
}
