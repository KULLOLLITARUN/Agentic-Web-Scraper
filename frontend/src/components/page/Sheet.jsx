/** The frame around the page: its address on top, the latest news below. */
export default function Sheet({ address, tools, children, footer }) {
  return (
    <div className="md:h-full flex flex-col bg-surface rounded-sm shadow-sheet overflow-hidden">
      <div className="shrink-0 flex items-center gap-2.5 h-9 px-3 border-b border-line text-xs text-muted">
        <span className="font-mono truncate min-w-0" title={address}>{address}</span>
        {tools && <span className="ml-auto shrink-0">{tools}</span>}
      </div>
      {children}
      <div className="shrink-0 px-3 py-2 border-t border-line font-mono text-xs text-muted truncate" aria-live="polite" title={typeof footer === 'string' ? footer : undefined}>
        {footer}
      </div>
    </div>
  );
}
