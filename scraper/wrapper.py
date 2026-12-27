"""
wrapper.py
~~~~~~~~~~
Learned selectors: read later pages of a site without asking the model.

After the model has read one page, :func:`learn` looks at where each value it
returned sits in the HTML and works out CSS selectors for the repeated item
block and for each field. :func:`apply` then reads another page of the same
site with those selectors alone, and refuses (returns the reason) when the
page doesn't look like the one it learned from, so the caller can fall back
to the model.

Nothing here is specific to a site or to a model provider.

A wrapper is only learned when every field's value can be found as it is on
the page (text, a number inside text, an attribute, a class name, or a list of
such elements). Values the model has to work out (a yes/no from wording, a
sum) can't be read by a selector, so those requests are never wrapped.
"""

import hashlib
import json
import os
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import diskcache
from bs4 import BeautifulSoup, Tag
from soupsieve import escape

#: Quote marks that sites put around text the model leaves out.
_QUOTES = "\u201c\u201d\"' "
#: A block needs at least this many repeats to count as a list of items.
MIN_ITEMS = 3
#: Share of the model's values that must be found inside the right block.
MIN_BLOCK_SHARE = 0.8
#: Share of records a field's selector must read the same as the model did.
MIN_FIELD_AGREEMENT = 0.8
#: A field may be filled this share as often as when it was learned.
FILL_SLACK = 0.8
#: Records used to vote for a field's selector (voting over all would be slow).
VOTERS = 12
#: Selectors tried per field, most voted first.
MAX_CANDIDATES = 30
#: Every this many accepted reads, the model reads the page too and the two answers are compared.
SPOT_CHECK_EVERY = 10
#: Share of values that must agree in that comparison, or the wrapper is dropped.
SPOT_CHECK_AGREEMENT = 0.9
#: A wrapper that has failed to fit this many times, and fits fewer than HEALTHY_BELOW of the time, is dropped.
RETIRE_AFTER = 3
HEALTHY_BELOW = 0.5
#: How long a stored wrapper is kept.
TTL_SECONDS = 30 * 24 * 3600
STORE_SIZE_LIMIT = 50 * 1024 * 1024

_TYPE_OF_VALIDATOR = {"string": "str", "float": "num", "int": "int", "list": "list", "bool": "bool"}


@dataclass
class Wrapper:
    """Selectors for one kind of page: the item block and how to read each field."""

    item: str
    fields: dict[str, dict[str, str]]  # name -> {"sel", "get", "type"}
    fill: dict[str, float]  # share of records that had each field when learned, in the order asked for
    learned_n: int = 0
    uses: int = 0  # pages read with it
    rejects: int = 0  # pages it did not fit
    drifts: int = 0  # spot-checks where it disagreed with the model
    previous: dict[str, Any] | None = None  # the wrapper this one replaced, to go back to
    types: dict[str, str] | None = None  # the types asked for when learned; None if learned before this was kept

    @property
    def names(self) -> list[str]:
        """Every field of the request, in order, with those that have no selector."""
        return list(dict.fromkeys([*self.fill, *self.fields]))

    @property
    def blank(self) -> list[str]:
        """Fields that were empty in every record when this was learned, so there was nothing to learn from."""
        return [name for name in self.names if name not in self.fields]

    @property
    def health(self) -> float:
        """Share of attempts that went well: pages read, against pages not fitting or disagreeing."""
        tried = self.uses + self.rejects + self.drifts
        return self.uses / tried if tried else 1.0

    @property
    def failing(self) -> bool:
        return self.rejects + self.drifts >= RETIRE_AFTER and self.health < HEALTHY_BELOW

    def fits_types(self, types: dict[str, str]) -> bool:
        """Whether this was learned for the same field types as *types* (from the validator).

        The same request can be read as other types than before, when the rules for
        type words change. A field left blank then may have been asked for as the wrong type.
        """
        if self.types is not None:
            return self.types == types
        return all(
            name in self.fields and self.fields[name]["type"] == _TYPE_OF_VALIDATOR.get(kind, "str")
            for name, kind in types.items() if name in self.names
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "item": self.item, "fields": self.fields, "fill": self.fill, "learned_n": self.learned_n,
            "uses": self.uses, "rejects": self.rejects, "drifts": self.drifts, "previous": self.previous,
            "types": self.types,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Wrapper":
        return cls(
            data["item"], data["fields"], data["fill"], data.get("learned_n", 0),
            data.get("uses", 0), data.get("rejects", 0), data.get("drifts", 0), data.get("previous"),
            data.get("types"),
        )

    def replacing(self, old: "Wrapper") -> "Wrapper":
        """This wrapper, remembering *old* (without its own history) so it can be gone back to."""
        self.previous = {**old.to_dict(), "previous": None}
        return self


# ── values ───────────────────────────────────────────────────────────────────


def _norm(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value)).strip().strip(_QUOTES).lower()


def _number(text: str | None) -> float | None:
    m = re.search(r"-?\d[\d,]*\.?\d*", text or "")
    if not m:
        return None
    try:
        return float(m.group().replace(",", ""))
    except ValueError:
        return None


def _dotted_thousands(text: str) -> bool:
    """Whether the number in *text* is written like "1.299" or "1.049,50", which :func:`_number` reads as 1.299."""
    m = re.search(r"\d[\d.,]*", text)
    return bool(m and re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?[.,]?", m.group()))


def _same(read: Any, wanted: Any, kind: str) -> bool:
    if kind in ("num", "int"):
        try:
            return read is not None and abs(float(read) - float(wanted)) < 1e-9
        except (TypeError, ValueError):
            return False
    return read is not None and _norm(read) == _norm(wanted)


_ELLIPSES = ("...", "\u2026")
#: Fewest characters before an ellipsis that say which longer text it was cut from.
_MIN_CUT_HEAD = 8


def _cut_head(value: Any) -> str | None:
    """The text before a trailing ellipsis, or None.

    Sites show long titles cut off ("Sapiens: A Brief History ...") and keep the
    whole text in an attribute, and a model copies what it sees.
    """
    if isinstance(value, str):
        text = value.rstrip()
        for dots in _ELLIPSES:
            if text.endswith(dots):
                head = _norm(text[: -len(dots)])
                return head if len(head) >= _MIN_CUT_HEAD else None
    return None


def _agrees(read: Any, wanted: Any, kind: str) -> bool:
    """:func:`_same`, but a value the model left cut off with "..." agrees with a longer text that begins the same."""
    if _same(read, wanted, kind):
        return True
    head = _cut_head(wanted) if kind == "str" else None
    return bool(head and read is not None and _norm(read).startswith(head) and len(_norm(read)) > len(head))


def _kind_of(value: Any) -> str:
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "num"
    if isinstance(value, list):
        return "list"
    return "str"


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == []


def _read_raw(el: Tag, getter: str) -> str:
    """The string one element gives under a getter: ``text``, ``attr:NAME`` or ``class_extra:A,B``."""
    if getter == "text":
        return el.get_text(" ", strip=True)
    how, _, arg = getter.partition(":")
    if how == "attr":
        v = el.get(arg)
        return " ".join(v) if isinstance(v, list) else (v or "")
    if how == "class_extra":  # the class names that are not part of the selector
        skip = set(arg.split(","))
        return " ".join(c for c in el.get("class", []) if c not in skip)
    return ""


def _read_uncut(el: Tag, getter: str) -> str:
    """:func:`_read_raw`, with text the site cut off ("Acer Aspire A5...") taken in full from the element's ``title``.

    Only some titles are long enough to be cut off. When none was on the page the
    selectors were learned from, the text and the ``title`` looked equally good there.
    """
    text = _read_raw(el, getter)
    head, full = _cut_head(text), el.get("title")
    return full if head and isinstance(full, str) and _norm(full).startswith(head) else text


def _read(block: Tag, spec: dict[str, str], read: Callable[[Tag, str], str] = _read_raw) -> Any:
    if spec["type"] == "list":
        return [read(e, spec["get"]) for e in block.select(spec["sel"])]
    el = block.select_one(spec["sel"])
    return read(el, spec["get"]) if el is not None else None


# ── learning ─────────────────────────────────────────────────────────────────


def _path(el: Tag, block: Tag) -> list[Tag]:
    out: list[Tag] = []
    while el is not None and el is not block:
        out.append(el)
        el = el.parent
    return out[::-1]


def _step_forms(el: Tag) -> list[str]:
    classes = el.get("class", [])
    forms = [f"{el.name}.{escape(c)}" for c in classes]  # "md:flex" and "#fff" are class names too
    if len(classes) > 1:
        forms.append(el.name + "".join(f".{escape(c)}" for c in classes))
    forms.append(el.name)
    return forms


def _selectors_for(el: Tag, block: Tag) -> list[str]:
    """Plausible selectors for *el* inside *block*, shortest ideas first."""
    steps = _path(el, block)
    if not steps:
        return []
    last = _step_forms(steps[-1])
    found = list(last)
    if len(steps) >= 2:
        for parent in _step_forms(steps[-2]):
            for tail in last:
                found += [f"{parent} > {tail}", f"{parent} {tail}"]
    found += ["." + escape(c) for c in steps[-1].get("class", [])]
    return list(dict.fromkeys(found))


def _holders(block: Tag, value: Any, kind: str) -> list[tuple[Tag, str]]:
    """Elements of *block* that hold *value*, each with the getter that reads it."""
    hits: list[tuple[Tag, str]] = []
    for el in block.find_all(True):
        getters = ["text"] + [f"attr:{a}" for a, v in el.attrs.items() if a != "class" and isinstance(v, str)]
        for getter in getters:
            read = _read_raw(el, getter)
            if kind in ("num", "int"):
                if _same(_number(read), value, "num"):
                    hits.append((el, getter))
            elif _agrees(read, value, kind):
                hits.append((el, getter))
        classes = el.get("class", [])
        if kind == "str" and value and _norm(value) in [_norm(c) for c in classes]:
            hits.append((el, "class_extra:" + ",".join(c for c in classes if _norm(c) != _norm(value))))
    # keep the tightest element: a wrapper whose whole text happens to hold the value is not it
    texts = [e for e, g in hits if g == "text"]
    return [(e, g) for e, g in hits if not (g == "text" and any(d is not e and e in d.parents for d in texts))]


def _block_groups(soup: BeautifulSoup) -> dict[tuple, list[Tag]]:
    groups: dict[tuple, list[Tag]] = {}
    for el in soup.find_all(True):
        groups.setdefault((el.name, tuple(el.get("class", []))), []).append(el)
    return {sig: els for sig, els in groups.items() if len(els) >= MIN_ITEMS}


def _holds(block: Tag, value: Any, kind: str) -> bool:
    if kind == "list":
        texts = {_norm(x.get_text(" ", strip=True)) for x in block.find_all(True)}
        return all(_norm(x) in texts for x in value)
    return bool(_holders(block, value, kind))


def learn(html: str, records: list[Any], types: dict[str, str] | None = None) -> tuple[Wrapper | None, str]:
    """Work out selectors from a page and the records the model read from it.

    *types* is ``{field: validator type}`` from the request; without it the types
    are taken from the values. Returns ``(wrapper, "ok")`` or ``(None, reason)``.
    """
    records = [r for r in records if isinstance(r, dict)]
    if len(records) < MIN_ITEMS:
        return None, "too few records to learn from"
    names = list(records[0])
    kinds = {}
    for name in names:
        if types and name in types:
            kinds[name] = _TYPE_OF_VALIDATOR.get(types[name], "str")
        else:
            kinds[name] = _kind_of(next((r[name] for r in records if not _empty(r.get(name))), ""))
    if "bool" in kinds.values():
        return None, "a yes/no field can't be read with a selector"

    soup = BeautifulSoup(html, "lxml")
    n = len(records)
    best: tuple[float, tuple, list[Tag]] | None = None
    for sig, blocks in _block_groups(soup).items():
        if len(blocks) < max(MIN_ITEMS, int(n * 0.8)) or len(blocks) > n * 1.5 + 2:
            continue
        found = total = 0
        for rec, block in zip(records, blocks):
            for name in names:
                value = rec.get(name)
                if _empty(value):
                    continue
                total += 1
                found += _holds(block, value, kinds[name])
        share = found / total if total else 0.0
        if best is None or share > best[0]:
            best = (share, sig, blocks)
    if best is None or best[0] < MIN_BLOCK_SHARE:
        return None, "no repeated block on the page holds the values"
    _, (tag, classes), blocks = best
    pairs = list(zip(records, blocks))

    spec: dict[str, dict[str, str]] = {}
    for name in names:
        if all(_empty(r.get(name)) for r in records):
            continue  # read as empty on later pages too; see Wrapper.blank
        kind = kinds[name]
        votes: Counter[tuple[str, str]] = Counter()
        for rec, block in pairs[:VOTERS]:
            value = rec.get(name)
            if _empty(value):
                continue
            if kind == "list":
                first = next((x for x in block.find_all(True) if _norm(x.get_text(" ", strip=True)) == _norm(value[0])), None)
                for sel in _selectors_for(first, block) if first is not None else []:
                    votes[(sel, "text")] += 1
            else:
                for el, getter in _holders(block, value, kind)[:6]:
                    for sel in _selectors_for(el, block):
                        votes[(sel, getter)] += 1
        chosen: tuple[float, str, str] | None = None
        chosen_key: tuple[float, int] = (-1.0, -1)
        ranked = sorted(votes.items(), key=lambda kv: (-kv[1], len(kv[0][0])))
        for (sel, getter), _count in ranked[:MAX_CANDIDATES]:
            agree = length = 0
            for rec, block in pairs:
                value, got = rec.get(name), _read(block, {"sel": sel, "get": getter, "type": kind})
                if _empty(value):
                    agree += _empty(got)
                elif kind == "list":
                    agree += sorted(_norm(x) for x in got) == sorted(_norm(x) for x in value)
                else:
                    agree += _agrees(_number(got) if kind in ("num", "int") else got, value, kind)
                    length += len(_norm(got)) if kind == "str" and got else 0
            share = agree / n
            # Most agreement first; among equals, the fuller text (the attribute over its cut-off display).
            key = (round(share, 6), length)
            if key > chosen_key:
                chosen, chosen_key = (share, sel, getter), key
            if share >= 0.999 and kind != "str":
                break
        if chosen is None or chosen[0] < MIN_FIELD_AGREEMENT:
            return None, f'no selector reads "{name}" the way the model did'
        spec[name] = {"sel": chosen[1], "get": chosen[2], "type": kind}

    item = tag + "".join(f".{escape(c)}" for c in classes)
    fill = {name: sum(1 for r in records if not _empty(r.get(name))) / n for name in names}
    return Wrapper(item, spec, fill, n, types=dict(types) if types is not None else None), "ok"


# ── applying ─────────────────────────────────────────────────────────────────


def apply(html: str, wrapper: Wrapper) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Read a page with learned selectors: ``(records, None)``, or ``(None, reason)`` to use the model."""
    soup = BeautifulSoup(html, "lxml")
    blocks = soup.select(wrapper.item)
    if len(blocks) < MIN_ITEMS:
        return None, f"only {len(blocks)} item blocks found"
    records: list[dict[str, Any]] = []
    for block in blocks:
        rec: dict[str, Any] = {}
        for name in wrapper.names:
            spec = wrapper.fields.get(name)
            if spec is None:
                rec[name] = None
                continue
            got = _read(block, spec, _read_uncut)
            kind = spec["type"]
            if kind == "list":
                rec[name] = got
            elif got in (None, ""):
                rec[name] = None
            elif kind == "int" and _dotted_thousands(got):
                return None, f'"{name}" has a number that can be read in two ways ({got.strip()[:40]})'
            elif kind in ("num", "int"):
                value = _number(got)
                rec[name] = int(value) if kind == "int" and value is not None and value == int(value) else value
            else:
                rec[name] = got
        records.append(rec)
    for name in wrapper.fields:
        filled = sum(1 for r in records if not _empty(r[name])) / len(records)
        if filled < wrapper.fill.get(name, 1.0) * FILL_SLACK - 1e-9:
            return None, f'"{name}" is filled in {filled:.0%} of records, was {wrapper.fill[name]:.0%}'
    return records, None


def agreement(wrapper: Wrapper, read: list[dict[str, Any]], model: list[Any]) -> float:
    """Share of values the selector-read records have the same as the model's, paired in page order.

    Records one side has and the other lacks count as all wrong, so a wrapper
    that finds too few or too many items disagrees too.
    """
    names = wrapper.names
    total = max(len(read), len(model)) * len(names)
    if not total:
        return 1.0
    same = 0
    for mine, theirs in zip(read, model):
        theirs = theirs if isinstance(theirs, dict) else {}
        for name in names:
            a, b = mine.get(name), theirs.get(name)
            if _empty(a) or _empty(b):
                same += _empty(a) and _empty(b)
                continue
            kind = wrapper.fields[name]["type"]
            if kind == "list":
                same += isinstance(b, list) and sorted(_norm(x) for x in a) == sorted(_norm(x) for x in b)
            else:
                same += _agrees(a, b, kind)
    return same / total


# ── storage ──────────────────────────────────────────────────────────────────


class WrapperStore:
    """Learned wrappers kept on disk, one per site and request."""

    def __init__(self, directory: str | os.PathLike | None = None, ttl: int = TTL_SECONDS) -> None:
        base = directory or os.environ.get("MARKPULL_CACHE_DIR")
        path = Path(base) / "wrappers" if base else Path(__file__).resolve().parent.parent / ".cache" / "markpull" / "wrappers"
        self._cache = diskcache.Cache(str(path), size_limit=STORE_SIZE_LIMIT)
        self._ttl = ttl

    @staticmethod
    def key(url: str, schema: str) -> str:
        host = (urlparse(url).hostname or "").lower()
        return hashlib.sha256(f"{host}\x00{schema}".encode("utf-8")).hexdigest()

    def get(self, key: str, types: dict[str, str] | None = None) -> Wrapper | None:
        """The stored wrapper, or None if there is none or it was learned for other *types*."""
        stored = self._cache.get(key)
        if stored is None:
            return None
        try:
            wrapper = Wrapper.from_dict(json.loads(stored))
        except (ValueError, KeyError, TypeError):
            return None
        return wrapper if types is None or wrapper.fits_types(types) else None

    def set(self, key: str, wrapper: Wrapper) -> None:
        self._cache.set(key, json.dumps(wrapper.to_dict()), expire=self._ttl)

    def delete(self, key: str) -> None:
        self._cache.delete(key)

    def close(self) -> None:
        self._cache.close()
