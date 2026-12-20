import React from 'react';
import Modal from './Modal';

export default function RulesModal({ isOpen, onClose }) {
  return (
    <Modal isOpen={isOpen} onClose={onClose} title="Rules of use" subtitle="Short and plain." width="max-w-md">
      <ul className="p-5 m-0 list-disc pl-9 space-y-2 text-sm text-muted">
        <li>This tool turns a public web page into data you describe in plain words.</li>
        <li>It follows each site's rules (robots.txt). If a site says no robots, it will not read that page.</li>
        <li>Do not use it on pages that need a login, or to collect private data.</li>
        <li>You are responsible for what you scrape and how you use it, including the site's terms.</li>
        <li>Runs use your own AI service key, so any usage is on your account.</li>
        <li>This is a shared server. It limits how much one visitor can ask for, and you may have to wait in line.</li>
      </ul>
    </Modal>
  );
}
