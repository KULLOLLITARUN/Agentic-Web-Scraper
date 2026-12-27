// Reads the plain-English field description the backend understands
// ("Each book: title (string), price (float)") into editable fields.
// The rules match _TYPE_KEYWORDS in scraper/validator.py: the type word that
// comes first counts ("text, the phone number" is text), and on a tie the first
// row here ("string list" is a list). tests/field_types.json checks both.

export const TYPES = [
  { id: 'string', label: 'text', word: 'string' },
  { id: 'float', label: 'number', word: 'float' },
  { id: 'int', label: 'whole number', word: 'int' },
  { id: 'bool', label: 'yes/no', word: 'boolean' },
  { id: 'list', label: 'list', word: 'list of strings' },
  { id: 'any', label: 'any', word: '' },
];

const TYPE_PATTERNS = [
  ['list', /\b(?:\w+ )?(?:list of \w+|list|array)\b/i],
  ['bool', /\bbool(?:ean)?\b|\b(?:yes|true)\s*(?:\/|\bor\b)\s*(?:no|false)\b(?!\s*\/)/i],
  ['int', /\b(?:int|integer|whole[ -]numbers?)\b/i],
  ['float', /\b(?:float|number|decimal|double)\b/i],
  ['string', /\b(?:str|string|text|url)\b/i],
];

/** "float, no currency symbol" -> { type: 'float', note: 'no currency symbol' } */
function readSpec(spec) {
  let first = null;
  for (const [type, word] of TYPE_PATTERNS) {
    const at = spec.search(word);
    if (at > -1 && (!first || at < first.at)) first = { type, word, at };
  }
  if (!first) return { type: 'any', note: spec };
  return { type: first.type, note: spec.replace(first.word, '').replace(/^[\s,]+|[\s,]+$/g, '') };
}

// Split on commas that aren't inside parentheses.
function splitTopLevel(text) {
  const parts = [];
  let depth = 0;
  let current = '';
  for (const ch of text) {
    if (ch === '(') depth += 1;
    if (ch === ')') depth = Math.max(0, depth - 1);
    if (ch === ',' && depth === 0) {
      parts.push(current);
      current = '';
    } else {
      current += ch;
    }
  }
  parts.push(current);
  return parts.map((p) => p.trim()).filter(Boolean);
}

/** The `{ name, type, note }` fields of a description, or `[]` when it is plain prose. */
export function parseFields(text) {
  const source = (text || '').trim();
  const colon = source.indexOf(':');
  const body = colon > -1 && colon < 40 ? source.slice(colon + 1) : source;
  const fields = [];
  for (const part of splitTopLevel(body)) {
    const match = part.match(/^([A-Za-z_]\w*)\s*(?:\(([^()]*)\))?\.?$/);
    if (!match) return [];
    fields.push({ name: match[1], ...readSpec((match[2] || '').trim()) });
  }
  return fields;
}
