// Reading the results: which field is a record's title, where its own page is,
// and how a column of numbers is written.

const IMAGE_KEY = /image|img|photo|picture|thumb|logo|avatar|icon/i;
const LINK_KEY = /url|link|href|website/i;

export const isUrl = (v) => typeof v === 'string' && /^https?:\/\//.test(v);
export const isEmpty = (v) => v === null || v === undefined || v === '' || (Array.isArray(v) && v.length === 0);

/** "No. 07": a record's number as shown everywhere (0-based index in). */
export const recordNo = (i) => String(i + 1).padStart(2, '0');
export const fieldLabel = (key) => key.replace(/_/g, ' ');

/** The field to use as a card's title: the first longish text that isn't a link. */
export function titleKey(cols, rows) {
  const sample = rows.slice(0, 10);
  return cols.find((c) => sample.some((r) => typeof r?.[c] === 'string' && !isUrl(r[c]) && r[c].length > 3)) || cols[0];
}

/** Where a record's own page is: a link field the user asked for, else the link found in its block on the page. */
export function itemUrl(row, href) {
  if (row && typeof row === 'object') {
    const key = Object.keys(row).find((k) => isUrl(row[k]) && LINK_KEY.test(k) && !IMAGE_KEY.test(k));
    if (key) return row[key];
  }
  return href || null;
}

const MAX_DECIMALS = 4;
const decimals = (n) => (String(n).split('.')[1] || '').length;

/**
 * `{ column: Intl.NumberFormat }` for the columns that hold only numbers. Every
 * value of a column gets the same number of decimals (50.1 next to 51.77 is
 * shown as 50.10), so the digits line up. 1997 is not written "1,997".
 */
export function numberFormats(rows, cols) {
  const formats = {};
  for (const col of cols) {
    const values = rows.map((r) => r?.[col]).filter((v) => !isEmpty(v));
    if (!values.length || !values.every((v) => typeof v === 'number')) continue;
    const digits = Math.min(MAX_DECIMALS, Math.max(...values.map(decimals)));
    formats[col] = new Intl.NumberFormat(undefined, {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
      useGrouping: 'min2',
    });
  }
  return formats;
}
