import { useState } from 'react';
import { DEFAULT_CONFIG, MAX_CHARS, MIN_CHARS } from '../../lib/config.js';
import { HOSTED } from '../../lib/hosted.js';
import Modal from './Modal.jsx';

// Keep the ids in sync with MODELS in scraper/brain.py; only the labels are shown.
const MODELS = [
  { id: 'openai/gpt-oss-120b', label: 'Best quality' },
  { id: 'openai/gpt-oss-20b', label: 'Faster' },
  { id: 'qwen/qwen3.8-27b', label: 'Alternative' },
];

function Field({ label, hint, children }) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-xs font-medium text-muted">{label}</span>
      {children}
      {hint && <span className="text-xs text-faint">{hint}</span>}
    </label>
  );
}

function SettingsForm({ config, onSave }) {
  const [form, setForm] = useState(config);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });

  const submit = (e) => {
    e.preventDefault();
    const chars = Number.parseInt(form.maxChars, 10) || DEFAULT_CONFIG.maxChars;
    onSave({ ...form, maxChars: Math.min(MAX_CHARS, Math.max(MIN_CHARS, chars)) });
  };

  return (
    <form id="settings-form" onSubmit={submit} className="p-5 flex flex-col gap-4">
      {!HOSTED && (
        <Field label="Backend URL" hint="Where the FastAPI server is running.">
          <input className="field font-mono text-[13px]" value={form.backendUrl} onChange={set('backendUrl')} />
        </Field>
      )}
      <Field label="AI quality" hint="Used first; if it is busy, another one answers instead.">
        <select className="field" value={form.model} onChange={set('model')}>
          <option value="">Automatic (recommended)</option>
          {MODELS.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
          {form.model && !MODELS.some((m) => m.id === form.model) && <option value={form.model}>Custom</option>}
        </select>
      </Field>
      <Field
        label={HOSTED ? 'AI service key' : 'API key'}
        hint={HOSTED ? 'Stays in this browser and is sent only with your requests.' : "Optional. Leave blank to use the server's .env key."}
      >
        <input type="password" autoComplete="off" className="field" value={form.apiKey} onChange={set('apiKey')} />
      </Field>
      <Field
        label="Max page text (characters)"
        hint={`Long pages are read in parts of 12,000 characters; text beyond this total is cut off. Higher catches more items on long pages but takes longer.${HOSTED ? ` This site allows up to ${MAX_CHARS.toLocaleString()}.` : ''}`}
      >
        <input type="number" min={MIN_CHARS} max={MAX_CHARS} step={1000} className="field" value={form.maxChars} onChange={set('maxChars')} />
      </Field>
    </form>
  );
}

export default function SettingsModal({ isOpen, onClose, config, onSave }) {
  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title="Settings"
      subtitle="Connection and model options."
      footer={
        <div className="ml-auto flex gap-2">
          <button type="button" onClick={onClose} className="btn-outline">Cancel</button>
          <button type="submit" form="settings-form" className="btn-primary">Save</button>
        </div>
      }
    >
      {/* A new key each time it opens: edits that were not saved are forgotten. */}
      <SettingsForm key={String(isOpen)} config={config} onSave={(next) => { onSave(next); onClose(); }} />
    </Modal>
  );
}
