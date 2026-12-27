// What the user asked for: the form's values, and how they become a request.

import { TYPES, parseFields } from './schema.js';

export const DEFAULT_OPTIONS = {
  retries: 3,
  expectList: true,
  scroll: true,
  maxScrolls: 5,
  loadMore: 3,
  maxPages: 1,
  headless: true,
  browser: 'chromium',
  readMode: 'model',
  allowBadCerts: false,
  fastPages: false,
};

export const withScheme = (url) => (/^https?:\/\//i.test(url.trim()) ? url.trim() : `https://${url.trim()}`);
/** A url without its scheme, "www." and trailing slash, as the form shows it. */
export const shortUrl = (url) => url.replace(/^https?:\/\/(www\.)?/i, '').replace(/\/$/, '');
/** Only the site's name. */
export const siteOf = (url) => shortUrl(url).split(/[/?#]/)[0];

/** The description the backend reads: the words, plus typed fields when on. */
export function buildRequest({ what, fields, useFields }) {
  const words = what.trim();
  const named = fields.filter((f) => f.name.trim());
  if (!useFields || !named.length) return words;
  const list = named.map((f) => {
    const word = TYPES.find((t) => t.id === f.type)?.word;
    const spec = [word, f.note.trim()].filter(Boolean).join(', ');
    return spec ? `${f.name.trim()} (${spec})` : f.name.trim();
  });
  return `${words || 'Each item'}: ${list.join(', ')}`;
}

export const sameRequest = (a, b) => withScheme(a.url) === withScheme(b.url) && buildRequest(a) === buildRequest(b);

/** The form filled from an example. */
export const formFromPreset = (preset) => ({ url: shortUrl(preset.url), what: preset.what, fields: parseFields(preset.schema) });

/** The form filled from a past run (older runs kept only the description). */
export const formFromRun = (run) => ({
  url: shortUrl(run.url),
  what: run.what ?? run.schema,
  fields: run.fields ?? parseFields(run.schema),
  useFields: run.useFields ?? false,
});
