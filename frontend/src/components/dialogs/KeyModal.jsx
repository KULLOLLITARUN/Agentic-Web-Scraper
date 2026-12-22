import { useState } from 'react';
import { KEY_LINK } from '../../lib/hosted.js';
import Modal from './Modal.jsx';

/** Hosted builds: the visitor brings their own AI service key. */
export default function KeyModal({ isOpen, onClose, onSave, onOpenRules, reason = '' }) {
  const [value, setValue] = useState('');
  const key = value.trim();

  const submit = (e) => {
    e.preventDefault();
    if (!key) return;
    setValue('');
    onSave(key);
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title="Add your AI service key"
      subtitle="This site reads pages with your own key."
      footer={
        <>
          <button type="button" onClick={onOpenRules} className="link text-[13px]">Rules of use</button>
          <button type="submit" form="key-form" disabled={!key} className="btn-primary">Save key</button>
        </>
      }
    >
      <form id="key-form" onSubmit={submit} className="p-5 flex flex-col gap-3">
        {reason && <p role="alert" className="m-0 text-sm text-pencil">{reason}</p>}
        <label className="flex flex-col gap-1.5">
          <span className="text-xs font-medium text-muted">AI service key</span>
          <input type="password" autoComplete="off" spellCheck={false} className="field font-mono text-[13px]" placeholder="paste your key" value={value} onChange={(e) => setValue(e.target.value)} />
        </label>
        <p className="m-0 text-xs text-muted">
          The key stays in this browser. It is sent only with your own requests and is never stored on the server.
        </p>
        {KEY_LINK && (
          <p className="m-0 text-[13px]">
            No key yet? <a href={KEY_LINK} target="_blank" rel="noopener noreferrer" className="link">Get a free one</a>.
          </p>
        )}
      </form>
    </Modal>
  );
}
