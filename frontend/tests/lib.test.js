import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import { errorHeading, suggestions } from '../src/lib/advice.js';
import { migrate } from '../src/lib/config.js';
import { columnsOf, fillRate, toCsv } from '../src/lib/export.js';
import { readNdjson } from '../src/lib/ndjson.js';
import { groupNotes } from '../src/lib/notes.js';
import { itemUrl, numberFormats, titleKey } from '../src/lib/records.js';
import { buildRequest, formFromRun, sameRequest, shortUrl, siteOf, withScheme } from '../src/lib/request.js';
import { parseFields } from '../src/lib/schema.js';
import { nextSort, view } from '../src/lib/view.js';
import { buildXlsx } from '../src/lib/xlsx.js';

test('a field description becomes editable fields and goes back unchanged', () => {
  const text = 'Each book: title (string), price (float, no currency symbol), tags (list of strings)';
  const fields = parseFields(text);
  assert.deepEqual(fields, [
    { name: 'title', type: 'string', note: '' },
    { name: 'price', type: 'float', note: 'no currency symbol' },
    { name: 'tags', type: 'list', note: '' },
  ]);
  assert.equal(buildRequest({ what: 'Each book', fields, useFields: true }), text);
});

test('the first type word counts, as on the server', () => {
  const cases = JSON.parse(readFileSync(new URL('../../tests/field_types.json', import.meta.url), 'utf8'));
  for (const [words, type] of cases) {
    const fields = parseFields(`Each item: x (${words})`);
    // "S, M or L" and the like are kept as the field's note.
    assert.deepEqual([words, fields[0]?.type], [words, type || 'any']);
    assert.equal(parseFields(buildRequest({ what: 'Each item', fields, useFields: true }))[0].type, type || 'any', words);
  }
});

test('text with a note about a number stays text', () => {
  const fields = [{ name: 'phone', type: 'string', note: 'the phone number' }];
  assert.deepEqual(parseFields(buildRequest({ what: 'Each shop', fields, useFields: true })), fields);
});

test('prose is not mistaken for fields', () => {
  assert.deepEqual(parseFields('every book with its title and price'), []);
  assert.deepEqual(parseFields(''), []);
});

test('the request is only the words unless fields are on', () => {
  const form = { what: ' every book ', fields: [{ name: 'title', type: 'string', note: '' }], useFields: false };
  assert.equal(buildRequest(form), 'every book');
  assert.equal(buildRequest({ ...form, useFields: true }), 'every book: title (string)');
  assert.equal(buildRequest({ ...form, what: '', useFields: true }), 'Each item: title (string)');
  assert.equal(buildRequest({ what: '', fields: [], useFields: true }), '');
});

test('addresses are shown short and sent whole', () => {
  assert.equal(withScheme(' example.com/a '), 'https://example.com/a');
  assert.equal(withScheme('http://example.com'), 'http://example.com');
  assert.equal(shortUrl('https://www.example.com/list/'), 'example.com/list');
  assert.equal(siteOf('https://www.example.com?q=1'), 'example.com');
});

test('the same request is recognised however its address is written', () => {
  const a = { url: 'example.com', what: 'every item', fields: [], useFields: false };
  assert.ok(sameRequest(a, { ...a, url: 'https://example.com' }));
  assert.ok(!sameRequest(a, { ...a, what: 'every price' }));
});

test('a run saved before the form kept its words still opens', () => {
  const form = formFromRun({ url: 'https://example.com/', schema: 'Each item: name (string)' });
  assert.equal(form.what, 'Each item: name (string)');
  assert.equal(form.fields[0].name, 'name');
  assert.equal(form.useFields, false);
});

test('old settings are brought up to date once', () => {
  const old = migrate({ model: 'qwen/qwen3.8-27b', maxChars: 12000, backendUrl: 'http://localhost:8000' });
  assert.deepEqual(old, { model: '', maxChars: 40000, backendUrl: 'http://localhost:8001' });
  const chosen = { version: 5, model: 'some-model', maxChars: 12000, backendUrl: 'http://localhost:8000' };
  assert.deepEqual(migrate(chosen), chosen);
  // A model picked by the provider's name becomes the choice it stood for; one we don't know is kept.
  assert.equal(migrate({ version: 4, model: 'openai/gpt-oss-20b' }).model, 'fast');
  assert.equal(migrate({ version: 4, model: 'some-model' }).model, 'some-model');
  assert.deepEqual(migrate({ version: 4 }), { version: 4 });
});

test('filtering needs every word; sorting puts empty values last both ways', () => {
  const rows = [{ n: 'Beta', p: 2 }, { n: 'alpha one', p: null }, { n: 'Alpha two', p: 10 }];
  assert.deepEqual(view(rows, 'alpha TWO').map((e) => e.i), [2]);
  assert.deepEqual(view(rows, '', { key: 'p', dir: 1 }).map((e) => e.i), [0, 2, 1]);
  assert.deepEqual(view(rows, '', { key: 'p', dir: -1 }).map((e) => e.i), [2, 0, 1]);
  assert.deepEqual([nextSort(null, 'p'), nextSort({ key: 'p', dir: 1 }, 'p'), nextSort({ key: 'p', dir: -1 }, 'p')],
    [{ key: 'p', dir: 1 }, { key: 'p', dir: -1 }, null]);
});

test('a number column gets one number of decimals, and years no separator', () => {
  const rows = [{ price: 50.1, year: 1997, mixed: 1 }, { price: 51.77, year: 2024, mixed: 'n/a' }, { price: null, year: 1984 }];
  const formats = numberFormats(rows, ['price', 'year', 'mixed']);
  assert.match(formats.price.format(50.1), /^50.10$/);
  assert.equal(formats.year.format(1997), '1997');
  assert.equal(formats.mixed, undefined);
});

test("a record's title and link are picked from its fields", () => {
  const row = { url: 'https://x.test/1', image_url: 'https://x.test/i.png', name: 'A long name' };
  assert.equal(titleKey(Object.keys(row), [row]), 'name');
  assert.equal(itemUrl(row, 'https://x.test/found'), 'https://x.test/1');
  assert.equal(itemUrl({ image_url: 'https://x.test/i.png' }, 'https://x.test/found'), 'https://x.test/found');
  assert.equal(itemUrl({ name: 'n' }), null);
});

const csvValue = (value) => toCsv([{ a: value }]).slice('"a"\n"'.length, -1);

test('website text can not run as a formula in a CSV', () => {
  for (const text of ['=1+1', '=HYPERLINK("http://bad.test","Click")', '+1+1', '-2+3', '@SUM(A1)', ' =1+1', '\t=1+1', '\rx', '\nx', '＝1+1', '-cmd|x', '--5']) {
    assert.equal(csvValue(text), `'${text}`.replace(/"/g, '""'), JSON.stringify(text));
  }
  assert.equal(csvValue('+91 98765 43210'), "'+91 98765 43210");
  assert.equal(csvValue('+1-800-555'), "'+1-800-555"); // Excel would work out the sum
  assert.equal(csvValue('@name'), "'@name");
  assert.equal(toCsv([{ '=1+1': 'x' }]), `"'=1+1"\n"x"`); // column names too
  assert.equal(toCsv(['=1+1']), `"value"\n"'=1+1"`); // and plain lists
});

test('ordinary values are the same in a CSV', () => {
  for (const text of ['-5', '+3.5', '-10%', '-1,200.50', '-', '5', '', 'a=b', 'well-known', 'me@x.test', 'Café ₹500', 'हिन्दी', '日本語', "'quoted'"]) {
    assert.equal(csvValue(text), text);
  }
  assert.deepEqual([-5, 1.5, true, null, undefined].map(csvValue), ['-5', '1.5', 'true', '', '']);
  assert.equal(csvValue(['=1+1']), '[""=1+1""]'); // a list starts with [, which is never a formula
});

test('CSV quotes what needs it and keeps every column', () => {
  assert.equal(toCsv([{ a: 'x "y", z', b: 1 }, { c: ['p', 'q'] }]), '"a","b","c"\n"x ""y"", z","1",""\n"","","[""p"",""q""]"');
  assert.equal(toCsv(['one', 'two']), '"value"\n"one"\n"two"');
  assert.deepEqual(columnsOf([{ a: 1 }, { b: 2 }]), ['a', 'b']);
  assert.equal(fillRate([{ a: 1, b: null }, { a: 0, b: false }]), 0.75);
});

test('the Excel file is a zip holding the sheet, with numbers kept as numbers', () => {
  const text = new TextDecoder('latin1').decode(buildXlsx([{ name: 'A & B', price: 5 }], ['name', 'price']));
  assert.ok(text.startsWith('PK'));
  assert.ok(text.includes('A &amp; B'));
  assert.ok(text.includes('<c r="B2"><v>5</v></c>'));
});

test('events split across network chunks are put back together', async () => {
  const chunks = ['{"a":', '1}\n\n{"b"', ':"é"}\n{"c":3}'].map((s) => new TextEncoder().encode(s));
  const events = [];
  for await (const e of readNdjson(new Response(new ReadableStream({
    start(c) {
      chunks.forEach((x) => c.enqueue(x));
      c.close();
    },
  })))) events.push(e);
  assert.deepEqual(events, [{ a: 1 }, { b: 'é' }, { c: 3 }]);
});

test('warnings of one kind become one note that says where', () => {
  const notes = groupNotes([
    'Page 2: Page text was cut off at 40,000 of 61,204 characters.',
    'Page 3: Page text was cut off at 40,000 of 50,000 characters.',
    'Something new happened.',
  ]);
  assert.equal(notes.length, 2);
  assert.deepEqual([notes[0].id, notes[0].where, notes[0].details.length], ['cutoff', 'pages 2–3', 2]);
  assert.deepEqual([notes[1].summary, notes[1].details], ['Something new happened.', []]);
});

test('an error names what failed, and advice never repeats the message', () => {
  assert.equal(errorHeading({ step: 'fetch', message: 'Timeout' }), "The page didn't load.");
  assert.equal(errorHeading({ step: 'fetch', message: 'Failed to fetch' }), "The backend didn't answer.");
  assert.match(suggestions({ step: 'fetch', message: 'Failed to fetch' })[0], /start\.bat/);
  assert.deepEqual(suggestions({ step: 'infer', message: "The AI service's usage limit was reached. Try again in a minute." }), []);
  assert.deepEqual(suggestions({ step: 'infer', message: "The AI service doesn't know this model or address. Check MARKPULL_AI_URL and MARKPULL_AI_MODELS in .env." }), []);
  assert.match(suggestions({ step: 'fetch', message: 'There are no saved selectors for this site' })[0], /Hybrid/);
  assert.equal(suggestions({ step: 'infer', message: 'Odd' }).length, 1);
});

test('a site with a bad certificate is explained, without advice that does not help', () => {
  const message = "The security certificate of x.test has expired or isn't valid yet, so this may not be the real site. Markpull stopped.";
  assert.equal(errorHeading({ step: 'fetch', message }), "This site couldn't prove who it is.");
  assert.deepEqual(suggestions({ step: 'fetch', message }), []);
  const [note] = groupNotes(["The security certificate of x.test belongs to another site. It was opened anyway, as you asked, so check that the records look right."]);
  assert.equal(note.title, "This site couldn't prove who it is");
});

test('a run stopped early says why, by you or by a problem', () => {
  const [mine] = groupNotes(["You stopped the run after page 3, so later pages weren't read."]);
  assert.deepEqual([mine.title, mine.summary, mine.details], ['Stopped early', "You stopped the run after page 3, so later pages weren't read.", []]);
  const [broken] = groupNotes(['Stopped after page 2: Lost connection to the backend before the scrape finished.']);
  assert.deepEqual([broken.title, broken.details.length], ['Stopped early', 1]);
});

test('a field left blank by saved selectors is one note for all pages', () => {
  const said = 'Left blank by the saved selectors: "ot". No record had a value there on the page they were learned from.';
  const notes = groupNotes([`Page 2: ${said}`, `Page 3: ${said}`]);
  assert.deepEqual([notes.length, notes[0].title, notes[0].where], [1, 'Fields left blank', 'pages 2–3']);
});

test('whole-number fields that turned out to have decimals are one note that says which', () => {
  const said = ['price', 'weight'].map((name) => `"${name}" has decimals on the page, so the exact numbers were kept instead of whole ones.`);
  const [note, ...rest] = groupNotes(said);
  assert.equal(rest.length, 0);
  assert.deepEqual([note.title, note.summary, note.details], ['Exact numbers kept', said.join(' '), []]);
});
