import { X } from 'lucide-react';
import { useEffect, useId, useRef } from 'react';

/**
 * A dialog on the browser's own <dialog>: it keeps the keyboard inside, closes
 * on Esc and gives focus back to the button that opened it.
 */
export default function Modal({ isOpen, onClose, title, subtitle, children, footer, width = 'max-w-md' }) {
  const ref = useRef(null);
  const titleId = useId();

  useEffect(() => {
    if (isOpen && !ref.current.open) ref.current.showModal();
    if (!isOpen && ref.current.open) ref.current.close();
  }, [isOpen]);

  return (
    // The dialog's box is only its padding-free panel, so a press on the dialog itself is on the backdrop.
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- the keyboard has Esc and the close button
    <dialog ref={ref} aria-labelledby={titleId} onClose={() => isOpen && onClose()}
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}
      className={`dialog m-auto w-[calc(100%-2rem)] ${width} p-0 bg-surface text-fg border border-line rounded-md shadow-pop`}>
      <div className="flex flex-col max-h-[85dvh]">
        <div className="px-5 py-4 flex items-start justify-between gap-4 border-b border-line">
          <div>
            <h2 id={titleId} className="m-0 text-base font-semibold">{title}</h2>
            {subtitle && <p className="m-0 text-sm text-muted mt-0.5">{subtitle}</p>}
          </div>
          <button type="button" onClick={onClose} className="btn-ghost w-8 px-0 -mr-1.5" aria-label="Close">
            <X size={17} />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto">{children}</div>
        {footer && <div className="px-5 py-3 border-t border-line flex items-center justify-between gap-3">{footer}</div>}
      </div>
    </dialog>
  );
}
