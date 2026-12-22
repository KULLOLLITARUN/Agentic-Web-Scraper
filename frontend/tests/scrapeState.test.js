import assert from 'node:assert/strict';
import { test } from 'node:test';
import { initial, reducer } from '../src/lib/scrapeState.js';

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
