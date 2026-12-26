import { isEmpty } from './records.js';
import { buildXlsx } from './xlsx.js';

function download(filename, content, type) {
  const blob = new Blob([content], { type });
  const href = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = href;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(href);
}

const stamp = () => new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-');

export function toRows(data) {
  if (data == null) return [];
  return Array.isArray(data) ? data : [data];
}

export function columnsOf(rows) {
  const seen = new Set();
  for (const row of rows) {
    if (row && typeof row === 'object' && !Array.isArray(row)) Object.keys(row).forEach((k) => seen.add(k));
  }
  return [...seen];
}

/** Rows as objects: a list of plain values becomes one "value" column. */
const asRecords = (rows) => (rows.every((r) => r && typeof r === 'object' && !Array.isArray(r)) ? rows : rows.map((value) => ({ value })));

// A spreadsheet runs CSV text that starts like this as a formula (some versions
// take the full-width signs too), and a page can hold any text.
const FORMULA = /^(\s*[=+\-@＝＋－＠]|[\t\r\n])/;
// "-5", "+3.5", "-1,200.50", "-10%" and a lone "-" mean what they say.
const PLAIN = /^\s*([+-]?\d[\d,]*(\.\d+)?%?|-)\s*$/;
/** Website text with a ' in front when a spreadsheet would run it, so it is shown as text. */
const asText = (text) => (FORMULA.test(text) && !PLAIN.test(text) ? `'${text}` : text);

function csvCell(v) {
  const text = v == null ? '' : typeof v === 'object' ? JSON.stringify(v) : typeof v === 'string' ? asText(v) : String(v);
  return `"${text.replace(/"/g, '""')}"`;
}

export function toCsv(data) {
  const rows = asRecords(toRows(data));
  const cols = columnsOf(rows);
  return [cols, ...rows.map((r) => cols.map((c) => r[c]))].map((line) => line.map(csvCell).join(',')).join('\n');
}

const BOM = '\uFEFF'; // tells Excel the file is UTF-8, so é, ₹ and other scripts are read right

export function downloadCsv(data) {
  if (toRows(data).length) download(`scrape-${stamp()}.csv`, BOM + toCsv(data), 'text/csv;charset=utf-8');
}

export function downloadXlsx(data) {
  const rows = asRecords(toRows(data));
  if (!rows.length) return;
  download(`scrape-${stamp()}.xlsx`, buildXlsx(rows, columnsOf(rows)), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');
}

export function downloadJson(data) {
  download(`scrape-${stamp()}.json`, JSON.stringify(data, null, 2), 'application/json');
}

/** Share of fields (across all records) that have a value. */
export function fillRate(data) {
  const rows = toRows(data);
  const cols = columnsOf(rows);
  if (!rows.length || !cols.length) return null;
  const filled = rows.reduce((sum, row) => sum + cols.filter((c) => !isEmpty(row?.[c])).length, 0);
  return filled / (rows.length * cols.length);
}
