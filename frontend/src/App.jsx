import { useEffect, useState } from 'react';
import Composer from './components/composer/Composer.jsx';
import HistoryModal from './components/dialogs/HistoryModal.jsx';
import KeyModal from './components/dialogs/KeyModal.jsx';
import RulesModal from './components/dialogs/RulesModal.jsx';
import SettingsModal from './components/dialogs/SettingsModal.jsx';
import Header from './components/Header.jsx';
import PagePanel from './components/page/PagePanel.jsx';
import FoundPanel from './components/results/FoundPanel.jsx';
import Segmented from './components/Segmented.jsx';
import { pageTitle } from './lib/brand.js';
import { loadConfig, saveConfig } from './lib/config.js';
import { HOSTED, limitOptions } from './lib/hosted.js';
import { scrollBehavior } from './lib/motion.js';
import { PRESETS } from './lib/presets.js';
import { DEFAULT_OPTIONS, buildRequest, formFromPreset, formFromRun, shortUrl, withScheme } from './lib/request.js';
import { useRuns } from './lib/useRuns.js';
import { useScrape } from './lib/useScrape.js';
import { useSelectorStatus } from './lib/useSelectorStatus.js';
import { useTheme } from './lib/useTheme.js';

const NO_FLASH = { i: null, n: 0 };
const firstForm = () => ({ ...formFromPreset(PRESETS[0]), useFields: false, options: limitOptions(DEFAULT_OPTIONS) });

const isPhone = () => window.matchMedia('(max-width: 767px)').matches;
/** Do something to an element once React has drawn the change that shows it. */
const afterDraw = (selector, act) => requestAnimationFrame(() => {
  const el = document.querySelector(selector);
  if (el) act(el);
});
const focusOn = (selector) => afterDraw(selector, (el) => el.focus());

function tabTitle({ status, result }) {
  if (status === 'running') return 'Reading…';
  if (status === 'error') return 'Stopped';
  return result ? `${result.items} ${result.items === 1 ? 'record' : 'records'}` : '';
}

export default function App() {
  const [theme, toggleTheme] = useTheme();
  const [form, setForm] = useState(firstForm);
  const [sweep, setSweep] = useState(0); // counts examples picked, so the blanks they fill are highlighted
  const [config, setConfig] = useState(loadConfig);
  const [pane, setPane] = useState('found'); // phones: which panel is showing
  const [focus, setFocus] = useState(null); // the record shown both on the page and in the results
  const [flash, setFlash] = useState(NO_FLASH); // a record picked in the results: its mark blinks
  const [dialog, setDialog] = useState(null); // 'history' | 'settings'
  const [keyAsk, setKeyAsk] = useState(HOSTED && !config.apiKey ? '' : null); // hosted: why a key is asked for, or null
  const [shown, setShown] = useState(null); // the finished run on screen, as kept in the history
  const [rulesOpen, setRulesOpen] = useState(false);
  const runs = useRuns();
  const scrape = useScrape();
  const { state } = scrape;
  const running = state.status === 'running';
  const started = running || state.status === 'error' || Boolean(state.result);

  const title = tabTitle(state);
  useEffect(() => {
    document.title = pageTitle(title);
  }, [title]);

  const selectorStatus = useSelectorStatus({
    base: config.backendUrl,
    url: form.url.trim() ? withScheme(form.url) : '',
    schema: buildRequest(form),
    enabled: !HOSTED && form.options.readMode !== 'model' && form.options.expectList,
  });

  const changeForm = (patch) => setForm((f) => ({ ...f, ...patch }));
  const changeConfig = (next) => {
    setConfig(next);
    saveConfig(next);
  };
  const clearMarking = () => {
    setFocus(null);
    setFlash(NO_FLASH);
  };

  const missingKey = () => {
    if (!HOSTED || config.apiKey) return false;
    setKeyAsk('Add your key to run a scrape.');
    return true;
  };

  /** Start reading. `request` is what the history keeps of it; `base` is the stopped run it goes on with. */
  const read = (request, base = null) => {
    clearMarking();
    setPane('page'); // phones follow the run: the page while it is read, then the results
    scrape.run({ url: request.url, schema: request.schema, ...limitOptions(request.options), ...config }, {
      base,
      onDone: (result) => {
        setPane('found');
        const entry = {
          ...request,
          id: base?.id ?? Date.now(),
          timestamp: new Date().toLocaleString(),
          itemsCount: result.items,
          pagesScraped: result.pages,
          elapsed: result.elapsed,
          data: result.data,
          warnings: result.warnings,
          selectorPages: result.selectorPages,
          resume: result.resume,
          links: result.links,
        };
        setShown(entry);
        runs.addRun(entry);
      },
      onError: ({ code, message }) => {
        setPane('found');
        if (HOSTED && code === 'key') setKeyAsk(message);
      },
    });
  };

  const run = (from = form) => {
    if (missingKey()) return;
    const { what, fields, useFields, options } = from;
    const schema = buildRequest(from);
    if (!from.url.trim() || !schema) return;
    runs.countRun();
    read({ url: withScheme(from.url), schema, what, fields, useFields, options });
  };

  /** Go on with the stopped run on screen, with the request and options it had. */
  const continueRun = () => {
    if (missingKey()) return;
    const { url, schema, what, fields, useFields, options } = shown;
    changeForm({ ...formFromRun(shown), options });
    read({ url, schema, what, fields, useFields, options }, shown);
  };

  /** Fill the form from a saved request; returns the form it made. */
  const fillFromSaved = ({ url, what, fields, useFields, options }) => {
    const next = { url: shortUrl(url), what, fields, useFields, options: limitOptions({ ...form.options, ...options }) };
    setForm(next);
    setDialog(null);
    return next;
  };
  const editSaved = (entry) => {
    fillFromSaved(entry);
    focusOn('#words');
  };
  const runSaved = (entry) => run(fillFromSaved(entry));

  const pickExample = (preset) => {
    changeForm(formFromPreset(preset));
    setSweep((n) => n + 1);
    focusOn('#run');
  };
  const openRun = (entry) => {
    changeForm(formFromRun(entry));
    clearMarking();
    scrape.load(entry);
    setShown(entry);
    setPane('found');
    setDialog(null);
  };
  const goHome = () => {
    clearMarking();
    scrape.reset();
  };

  // Picked in the results: show it on the page and blink its mark (phones switch panel).
  const pickInResults = (i) => {
    setFocus(i);
    setFlash((f) => ({ i, n: f.n + 1 }));
    if (isPhone()) setPane('page');
  };
  // Picked on the page: show its card or row (phones switch panel).
  const pickOnPage = (i) => {
    setFocus(i);
    if (isPhone()) setPane('found');
    afterDraw(`[data-record="${i}"]`, (el) => el.scrollIntoView({ block: 'nearest', behavior: scrollBehavior() }));
  };

  const found = running ? state.total : state.result?.items ?? 0;
  const panel = (id) => `${started && pane !== id ? 'hidden md:block' : ''} md:min-h-0`;

  return (
    <div className="min-h-dvh md:flex md:flex-col">
      <Header
        runNumber={started && runs.count ? runs.count : null}
        onHome={goHome}
        onOpenHistory={() => setDialog('history')}
        historyCount={runs.history.length}
        onOpenSettings={() => setDialog('settings')}
        onOpenRules={HOSTED ? () => setRulesOpen(true) : null}
        theme={theme}
        onToggleTheme={toggleTheme}
      />
      <Composer form={form} onChange={changeForm} sweep={sweep} selectorStatus={selectorStatus} running={running}
        onRun={() => run()} onStop={scrape.cancel} onSave={() => runs.saveRequest({ ...form, url: withScheme(form.url) })} />

      {started && (
        <div className="md:hidden sticky top-[54px] z-20 bg-bg px-4 py-2 border-b border-line">
          <Segmented fill label="Panel" value={pane} onChange={setPane} options={[{ id: 'page', text: 'The page' }, { id: 'found', text: `Found ${found}` }]} />
        </div>
      )}

      <main className="px-4 md:px-7 pt-4 md:pt-5 pb-24 md:pb-6 flex flex-col gap-7 md:grow md:basis-0 md:min-h-[480px] md:grid md:grid-rows-[minmax(0,1fr)] md:grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] md:gap-7">
        <section aria-label="The page" className={panel('page')}>
          <PagePanel state={state} address={form.url} focus={focus} flash={flash} onFocus={setFocus} onPick={pickOnPage} />
        </section>
        <section aria-label="What it found" className={panel('found')}>
          <FoundPanel state={state} form={form} saved={runs.saved} onRunSaved={runSaved} onPickExample={pickExample}
            onEdit={() => focusOn('#words')} onRerun={() => run()} onContinue={continueRun} onOpenSettings={() => setDialog('settings')}
            focus={focus} onFocus={setFocus} onPick={pickInResults} />
        </section>
      </main>

      <HistoryModal isOpen={dialog === 'history'} onClose={() => setDialog(null)} history={runs.history} onSelectRun={openRun} onClearHistory={runs.clearHistory}
        saved={runs.saved} onRunSaved={runSaved} onEditSaved={editSaved} onDeleteSaved={runs.deleteSaved} />
      <SettingsModal isOpen={dialog === 'settings'} onClose={() => setDialog(null)} config={config} onSave={changeConfig} />
      {HOSTED && (
        <>
          <KeyModal isOpen={keyAsk !== null} reason={keyAsk || ''} onClose={() => setKeyAsk(null)} onOpenRules={() => setRulesOpen(true)}
            onSave={(apiKey) => { changeConfig({ ...config, apiKey }); setKeyAsk(null); }} />
          <RulesModal isOpen={rulesOpen} onClose={() => setRulesOpen(false)} />
        </>
      )}
    </div>
  );
}
