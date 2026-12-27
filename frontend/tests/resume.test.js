import assert from 'node:assert/strict';
import { test } from 'node:test';
import { groupNotes } from '../src/lib/notes.js';
import { continueFrom, joinResults, repeatNote, resumePoint, withoutStopNotes } from '../src/lib/resume.js';
import { initial, partialResult, reducer } from '../src/lib/scrapeState.js';

const at = (n) => `https://x.test/${n}`;
const opened = (page, url = at(page)) => ({ type: 'step', step: 'fetch', page, url });
const done = (page, names, next = at(page + 1)) => ({
  type: 'page_done', page, items: names.length, total_items: 0, records: names.map((name) => ({ name })), fingerprint: `f${page}`, ...(next && { next_url: next }),
});
const twoPages = [opened(1), done(1, ['a', 'b']), opened(2), done(2, ['c'])];

test('a stopped run goes on at the page it was reading', () => {
  assert.deepEqual(resumePoint([...twoPages, opened(3)], 5), { page: 3, url: at(3), visited: [at(1), at(2)], seen: ['f1', 'f2'], counts: [2, 1] });
});

test('it goes on at the next link when the run stopped between two pages', () => {
  assert.equal(resumePoint(twoPages, 5).url, at(3));
});

test('it goes on past a repeated page that was skipped', () => {
  const point = resumePoint([opened(1), done(1, ['a'], at('copy')), opened(2, at('copy')), { type: 'page_skipped', page: 2, url: at('copy') }, opened(2)], 5);
  assert.deepEqual([point.page, point.url, point.visited], [2, at(2), [at(1), at('copy')]]);
});

test('there is nothing to go on with before page 1 is done, at the page limit or at the end of the list', () => {
  assert.equal(resumePoint([opened(1)], 5), null);
  assert.equal(resumePoint(twoPages, 2), null);
  assert.equal(resumePoint([opened(1), done(1, ['a'], null)], 5), null);
});

const rows = (...names) => names.map((name) => ({ name }));
const base = {
  id: 7, data: rows('a', 'b', 'c'), pagesScraped: 2, elapsed: '4.0', selectorPages: [2],
  warnings: ['Page 2: Page text was cut off at 5', "You stopped the run after page 2, so later pages weren't read."],
  resume: resumePoint([...twoPages, opened(3)], 5),
  links: { 0: at('a') },
};

test('a run can be stopped and continued more than once', () => {
  const again = resumePoint([opened(3), done(3, ['d']), opened(4)], 5, base);
  assert.deepEqual(again, { page: 4, url: at(4), visited: [at(1), at(2), at(3)], seen: ['f1', 'f2', 'f3'], counts: [2, 1, 1] });
  // Stopped again before it read anything new: the same place as before.
  assert.deepEqual(resumePoint([opened(3)], 5, base), base.resume);
  assert.deepEqual(resumePoint([], 5, base), base.resume);
});

test('the request says where to go on and what was read', () => {
  assert.deepEqual(continueFrom(base), { page: 3, items: 3, visited: [at(1), at(2)], seen_pages: ['f1', 'f2'] });
});

test('both parts become one result, without the note that it stopped', () => {
  const result = { data: rows('d', 'e'), items: 2, pages: 1, elapsed: '1.5', warnings: ['new'], selectorPages: [3], selectorNotice: null };
  assert.deepEqual(joinResults(base, result, [opened(3), done(3, ['d', 'e'])]), {
    data: rows('a', 'b', 'c', 'd', 'e'), items: 5, pages: 3, elapsed: '5.5', warnings: [base.warnings[0], 'new'], selectorPages: [2, 3], selectorNotice: null,
  });
  assert.equal(joinResults(null, result, []), result);
});

test('records that come twice are pointed out, not removed', () => {
  const note = repeatNote(base.data, done(3, ['c', 'd']));
  assert.match(note, /^Page 3: 1 of its 2 records/);
  assert.deepEqual(groupNotes([note]).map((n) => [n.id, n.where]), [['moved', 'page 3']]);
  assert.equal(repeatNote(base.data, done(3, ['d'])), null);
  assert.equal(repeatNote(rows('a', 'a'), done(3, ['a'])), null); // repeats are normal in this list
  assert.equal(repeatNote(base.data, undefined), null);
});

test('both ways of stopping offer to go on', () => {
  for (const note of [base.warnings[1], 'Stopped after page 2: page 3 (x) failed: y']) {
    assert.equal(groupNotes([note])[0].action, 'continue');
    assert.deepEqual(withoutStopNotes([note, 'w']), ['w']);
  }
});

const request = { url: at(1), schema: 's', maxPages: 5 };

test('a continued run starts with the pages, records and pictures it had', () => {
  const shots = { 1: { image: 'i' } };
  const before = { ...initial, id: 4, status: 'done', shots, marks: { 1: [] }, pages: [{ n: 1, status: 'done', records: 2, html: 9 }] };
  const s = reducer(before, { type: 'start', now: 0, request, base });
  assert.deepEqual(s.links, base.links);
  assert.deepEqual([s.status, s.total, s.records, s.shots, s.warnings], ['running', 3, base.data, shots, [base.warnings[0]]]);
  assert.deepEqual(s.pages.map((p) => [p.n, p.status, p.records, p.html]), [[1, 'done', 2, 9], [2, 'done', 1, 0]]);

  const part = { type: 'part_done', part: 1, parts: 2, items: 4, total_items: 4 };
  const reading = [opened(3), part].reduce((state, event) => reducer(state, { type: 'event', event }), s);
  assert.equal(reading.total, 7);
});

test('a page read with selectors in the second part is counted', () => {
  const result = partialResult([opened(3), { type: 'selectors_used', page: 3, items: 1 }, done(3, ['d']), { type: 'selectors_used', page: 4, items: 1 }], 1, String);
  assert.deepEqual(result.selectorPages, [3]);
});
