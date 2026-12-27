// Groups the backend's warning sentences into short notes: one per kind of
// problem, saying where it happened ("pages 2–3"), with the full messages as
// details. Matches the wording in scraper/pipeline.py.

const KINDS = [
  { id: 'fallback', test: /backup model answered|was unavailable/, title: 'Backup model used', hint: 'It can miss items.', action: 'rerun' },
  { id: 'length', test: /hit its length limit/, title: 'Output cut short', hint: 'The model ran out of room; items after the cut are missing.' },
  { id: 'mismatch', test: /didn't match your fields/, title: "Some values don't match your fields", hint: 'Check the field types.' },
  { id: 'decimals', test: /has decimals on the page/, title: 'Exact numbers kept' },
  { id: 'cutoff', test: /cut off at|Only the first/, title: 'Page text cut off', hint: 'Items further down may be missing.', action: 'settings' },
  { id: 'short', test: /Only \d+ records here/, title: 'Fewer records than earlier pages', hint: 'It was read twice; the page may be shorter, or some were missed.', action: 'rerun' },
  { id: 'stopped', test: /Stopped after page/, title: 'Stopped early', hint: 'Something went wrong after that; the records from the finished pages are kept.', action: 'continue' },
  { id: 'certificate', test: /^The security certificate of/, title: "This site couldn't prove who it is" },
  { id: 'browser', test: /blocked the normal browser/, title: 'Stealth browser used' },
  { id: 'fast', test: /not the faster way/, title: 'Fast later pages not used' },
  { id: 'blank', test: /^(Page \d+: )?Left blank by the saved selectors/, title: 'Fields left blank', hint: 'They were empty on the page the selectors were learned from. Read with the AI model to fill them.' },
  { id: 'cancelled', test: /You stopped the run/, title: 'Stopped early', action: 'continue' },
  { id: 'moved', test: /records were on the earlier pages too/, title: 'The list may have changed' },
];
const OTHER = { id: 'other', title: 'Note' };

const PAGE = /^Page (\d+): /;
const PART = /Part (\d+) of (\d+): /;

/** "page 2", "pages 2–4", "pages 1, 3", or '' for none. */
function where(word, numbers) {
  const sorted = [...new Set(numbers)].toSorted((a, b) => a - b);
  if (!sorted.length) return '';
  if (sorted.length === 1) return `${word} ${sorted[0]}`;
  const [first, last] = [sorted[0], sorted.at(-1)];
  return `${word}s ${last - first + 1 === sorted.length ? `${first}–${last}` : sorted.join(', ')}`;
}

export function groupNotes(warnings = []) {
  const groups = new Map();
  for (const message of warnings) {
    const kind = KINDS.find((k) => k.test.test(message)) || OTHER;
    const group = groups.get(kind.id) || { kind, messages: [], pages: [], parts: [] };
    const page = message.match(PAGE);
    const part = message.match(PART);
    if (page) group.pages.push(Number(page[1]));
    if (part) group.parts.push(Number(part[1]));
    group.messages.push(message.replace(PAGE, '').replace(PART, ''));
    groups.set(kind.id, group);
  }
  return [...groups.values()].map(({ kind, messages, pages, parts }) => ({
    id: kind.id,
    title: kind.title,
    action: kind.action,
    where: where('page', pages) || where('part', parts),
    // A message of no known kind is shown as it is, so it needs no details.
    summary: kind.hint || messages.join(' '),
    details: kind.hint ? messages : [],
  }));
}
