import assert from 'node:assert/strict';
import { test } from 'node:test';
import { initial, linksOf, partialResult, reducer } from '../src/lib/scrapeState.js';

const start = { type: 'start', now: 0, request: { url: 'https://x.test', schema: 's', maxPages: 3 } };
const event = (type, fields) => ({ type: 'event', event: { type, ...fields } });
const run = (...actions) => actions.reduce(reducer, initial);

const page1 = [
  event('step', { step: 'fetch', page: 1, url: 'https://x.test' }),
  event('step', { step: 'distill', html_chars: 2048 }),
  event('step', { step: 'infer', text_chars: 100, attempt: 1, max_attempts: 3 }),
  event('page_done', { page: 1, items: 20, total_items: 20 }),
];

test('a page goes from fetched to done with its counts', () => {
  const s = run(start, ...page1);
  assert.equal(s.total, 20);
  assert.deepEqual([s.pages[0].html, s.pages[0].text, s.pages[0].records, s.pages[0].status], [2048, 100, 20, 'done']);
});

test('parts of a long page add up on top of earlier pages', () => {
  const s = run(start, ...page1,
    event('step', { step: 'fetch', page: 2, url: 'https://x.test/2' }),
    event('step', { step: 'infer', text_chars: 50, attempt: 1, part: 1, parts: 2 }),
    event('step', { step: 'infer', text_chars: 70, attempt: 1, part: 2, parts: 2 }),
    event('part_done', { part: 2, parts: 2, items: 4, total_items: 9 }));
  assert.equal(s.total, 29);
  assert.equal(s.pages[1].text, 120);
});

test('a skipped repeat of a page does not leave two pages with one number', () => {
  const s = run(start, ...page1,
    event('step', { step: 'fetch', page: 2, url: 'https://x.test/?page=1' }),
    event('page_skipped', { page: 2, url: 'https://x.test/?page=1' }),
    event('step', { step: 'fetch', page: 2, url: 'https://x.test/?page=2' }));
  assert.deepEqual(s.pages.map((p) => p.n), [1, 2]);
  assert.equal(s.pages[1].url, 'https://x.test/?page=2');
});

test('waiting in line ends when the run starts', () => {
  assert.equal(run(start, event('queued', { position: 2 })).queued, 2);
  assert.equal(run(start, event('queued', { position: 2 }), page1[0]).queued, null);
  assert.equal(run(start, event('queued', { position: 2 }), { type: 'cancel' }).queued, null);
});

const pageDone = (page, records, total) => event('page_done', { page, items: records.length, total_items: total, records });
const a = { name: 'a' };
const b = { name: 'b' };
const c = { name: 'c' };

test('the records of finished pages add up while the run goes on', () => {
  const s = run(start, pageDone(1, [a, b], 2), event('page_skipped', { page: 2, url: 'https://x.test/?page=1' }), pageDone(2, [c], 3));
  assert.deepEqual(s.records, [a, b, c]);
  assert.deepEqual(reducer(s, start).records, []); // a new run starts empty
});

test('a page that sends no records (one record, or an older backend) leaves the list as it is', () => {
  assert.deepEqual(run(start, pageDone(1, [a], 1), event('page_done', { page: 2, items: 1, total_items: 2 })).records, [a]);
});

test('a run that ends early keeps the pages it finished', () => {
  const events = [
    pageDone(1, [a, b], 2), event('selectors_used', { page: 2, items: 1 }), event('warning', { message: 'w' }), pageDone(2, [c], 3),
    event('selectors_used', { page: 3, items: 9 }), event('part_done', { part: 1, parts: 2, items: 5, total_items: 5 }),
  ].map((action) => action.event);
  const result = partialResult(events, 4.26, (pages) => `after ${pages}`);
  assert.deepEqual(result, {
    data: [a, b, c], items: 3, pages: 2, elapsed: '4.3', warnings: ['w', 'after 2'], selectorPages: [2], selectorNotice: null, stopped: true,
  });
  const s = reducer(run(start), { type: 'done', result });
  assert.deepEqual([s.status, s.total, s.ticker], ['done', 3, 'Stopped: 3 records from 2 pages in 4.3s']);
});

test('a run that ends before a page is finished keeps nothing', () => {
  assert.equal(partialResult([], 1, String), null);
  assert.equal(partialResult([event('page_done', { page: 1, items: 1, total_items: 1 }).event], 1, String), null);
});

test('an unknown event changes nothing', () => {
  const s = run(start);
  assert.equal(reducer(s, event('something_new', {})), s);
});

test('finishing, failing and starting again', () => {
  const result = { data: [], items: 20, pages: 1, elapsed: '4.1', warnings: ['w'] };
  const done = run(start, page1[0], { type: 'done', result });
  assert.deepEqual([done.status, done.total, done.pages[0].status, done.warnings], ['done', 20, 'done', ['w']]);
  const failed = run(start, { type: 'error', now: 1500, message: 'no', step: 'fetch' });
  assert.deepEqual(failed.error, { message: 'no', step: 'fetch', code: null, elapsed: 1.5 });
  const again = reducer(failed, start);
  assert.deepEqual([again.error, again.status, again.id], [null, 'running', failed.id + 1]);
});

test('a browser changed after a block is shown, and a new run starts without it', () => {
  const once = run(start, event('browser_switched', { page: 1, browser: 'camoufox', again: false }));
  assert.equal(once.browser, 'camoufox');
  assert.match(once.ticker, /blocked the normal browser/);
  assert.match(reducer(once, event('browser_switched', { page: 1, browser: 'camoufox', again: true })).ticker, /once more/);
  assert.equal(reducer(once, start).browser, null);
});

test('a page read without the browser is marked, until it goes back to the browser', () => {
  const first = event('step', { step: 'fetch', page: 1, url: 'https://x.test/1' });
  const plain = event('step', { step: 'fetch', page: 2, url: 'https://x.test/2', fast: true });
  const fast = run(start, first, event('fast_pages_on', {}), plain);
  assert.deepEqual(fast.pages.map((p) => p.viaFast), [false, true]);
  const failed = reducer(fast, event('fast_page_failed', { page: 2, reason: 'the connection failed', off: false }));
  assert.match(failed.ticker, /Page 2 goes back to the browser: the connection failed/);
  const again = reducer(failed, event('step', { step: 'fetch', page: 2, url: 'https://x.test/2' }));
  assert.deepEqual(again.pages.map((p) => p.viaFast), [false, false]);
});

test('links come from the marks of a page, or on their own when it has no picture', () => {
  const marks = event('highlights', { page: 1, boxes: [{ i: 0, x: 1, href: 'https://x.test/a' }, { i: 1, x: 2 }] });
  const links = event('links', { page: 2, links: [{ i: 2, href: 'https://x.test/c' }] });
  const s = run(start, marks, links);
  assert.deepEqual(s.links, { 0: 'https://x.test/a', 2: 'https://x.test/c' });
  assert.deepEqual(Object.keys(s.marks), ['1']); // a link is not a mark
  assert.deepEqual(linksOf([marks.event, links.event], 9), s.links);
  assert.deepEqual(linksOf([marks.event, links.event], 2), { 0: 'https://x.test/a' }); // page 2 was never finished
  assert.deepEqual(reducer(s, start).links, {});
});
