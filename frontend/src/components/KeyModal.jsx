import React, { useEffect, useState } from 'react';
import Modal from './Modal';
import { KEY_LINK } from '../lib/hosted';

/** Hosted builds: the visitor brings their own AI service key. */
export default function KeyModal({ isOpen, onClose, onSave, onOpenRules, reason = '' }) {
  const [value, setValue] = useState('');
  useEffect(() => {
    if (isOpen) setValue('');
  }, [isOpen]);

  const submit = (e) => {
    e.preventDefault();
    if (!value.trim()) return;
    onSave(value.trim());
  };

  return (
    <Modal
      isOpen={isOpen}
      onClose={onClose}
      title="Add your AI service key"
      subtitle="This site reads pages with your own key."
      width="max-w-md"
      footer={
        <>
          <button type="button" onClick={onOpenRules} className="text-[13px] underline underline-offset-[3px] decoration-faint hover:decoration-fg">
            Rules of use
          </button>
          <button type="submit" form="key-form" disabled={!value.trim()} className="btn-primary disabled:opacity-40">
            Save key
          </button>
        </>
      }
    >
      <form id="key-form" onSubmit={submit} className="p-5 flex flex-col gap-3">
        {reason && <p role="alert" className="m-0 text-sm text-pencil">{reason}</p>}
        <label className="flex flex-col gap-1.5">
          <span className="label">AI service key</span>
          <input type="password" autoComplete="off" spellCheck={false} className="field font-mono text-[13px]" placeholder="paste your key" value={value} onChange={(e) => setValue(e.target.value)} />
        </label>
        <p className="m-0 text-xs text-muted">
          The key stays in this browser. It is sent only with your own requests and is never stored on the server.
        </p>
        {KEY_LINK && (
          <p className="m-0 text-[13px]">
            No key yet?{' '}
            <a href={KEY_LINK} target="_blank" rel="noopener noreferrer" className="underline underline-offset-[3px]">
              Get a free one
            </a>
            .
          </p>
        )}
      </form>
    </Modal>
  );
}
