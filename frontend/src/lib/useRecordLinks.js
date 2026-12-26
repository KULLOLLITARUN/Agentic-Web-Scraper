import { useEffect, useMemo, useState } from 'react';

export const canHover = () => window.matchMedia('(hover: hover)').matches;

/**
 * Ties the listed records to their marks on the page picture. `link(i)` gives a
 * row or card its handlers: hover (with a mouse) or press shows where the record
 * is, or says for a moment that it isn't marked (`missed`).
 */
export function useRecordLinks({ marks, onFocus, onPick }) {
  const placed = useMemo(() => new Map(Object.values(marks).flat().map((box) => [box.i, box])), [marks]);
  const [missed, setMissed] = useState(null); // a picked record that has no mark
  useEffect(() => {
    if (missed == null) return undefined;
    const t = setTimeout(() => setMissed(null), 2600);
    return () => clearTimeout(t);
  }, [missed]);

  const link = (i) => {
    if (!placed.has(i)) return { onClick: () => { onFocus(null); setMissed(i); } };
    const hover = canHover() && { onMouseEnter: () => onFocus(i), onMouseLeave: () => onFocus(null) };
    return { ...hover, onClick: () => { setMissed(null); onPick(i); } };
  };
  return { placed, missed, link };
}
