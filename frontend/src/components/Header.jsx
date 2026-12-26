import { BookOpen, History, Moon, Settings, Sun } from 'lucide-react';
import { APP_NAME } from '../lib/brand.js';

function NavButton({ icon: Icon, text, title, count = 0, onClick }) {
  return (
    <button type="button" onClick={onClick} className="btn-ghost" title={title} aria-label={title}>
      <Icon size={17} />
      <span className="hidden md:inline">{text}</span>
      {count > 0 && <span className="hidden md:inline font-mono text-xs text-faint">{count}</span>}
    </button>
  );
}

export default function Header({ runNumber, onHome, onOpenHistory, historyCount, onOpenSettings, onOpenRules, theme, onToggleTheme }) {
  const dark = theme === 'dark';
  return (
    <header className="sticky top-0 z-30 h-[54px] md:h-[58px] shrink-0 flex items-center gap-3 md:gap-4 px-4 md:px-7 bg-bg border-b border-line">
      <button type="button" onClick={onHome} className="flex items-baseline font-bold text-base tracking-tight whitespace-nowrap" aria-label="Markpull: new scrape">
        <span className="marker font-serif italic font-normal text-[25px] leading-none">{APP_NAME.lead}</span>
        <span className="ml-[6px]">{APP_NAME.rest}</span>
      </button>
      {runNumber != null && (
        <span className="hidden sm:inline-block font-mono text-xs px-2 py-0.5 border border-line2 rounded-sm text-muted">
          No. {String(runNumber).padStart(4, '0')}
        </span>
      )}
      <nav className="ml-auto flex items-center gap-0.5">
        <NavButton icon={History} text="Runs" title="Past runs" count={historyCount} onClick={onOpenHistory} />
        <NavButton icon={dark ? Sun : Moon} text={dark ? 'Light' : 'Dark'} title={`Switch to ${dark ? 'light' : 'dark'} mode`} onClick={onToggleTheme} />
        {onOpenRules && <NavButton icon={BookOpen} text="Rules" title="Rules of use" onClick={onOpenRules} />}
        <NavButton icon={Settings} text="Settings" title="Settings" onClick={onOpenSettings} />
      </nav>
    </header>
  );
}
