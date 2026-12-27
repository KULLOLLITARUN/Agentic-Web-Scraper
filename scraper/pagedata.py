"""
pagedata.py
~~~~~~~~~~~
Facts a page gives to search engines, put next to the items they describe.

Many sites describe what they list in ``<script type="application/ld+json">``
(schema.org data): exact dates, prices with their currency, ratings. The reader
of the page often sees less ("Tomorrow, 7 PM", or stars drawn as icons).

Each described item is looked up in the visible page and its extra facts are
added right after its name, as ``[page data: startDate 2027-01-03; price 12.50]``.
Items that can't be found on the page are left out: a separate list of them
could be read as more records, and would have no place to be marked.

Nothing here is specific to a site or to a kind of item.
"""

import html
import json
import re
from collections import defaultdict
from typing import Any, Iterator
from urllib.parse import urljoin

from bs4 import BeautifulSoup, NavigableString, Tag

#: Larger scripts are not parsed, and no more than this many items are described.
MAX_SCRIPT_CHARS = 2_000_000
MAX_RECORDS = 300
MAX_DEPTH = 12
#: Longest single value, and longest note added to one item.
MAX_VALUE_CHARS = 300
MAX_NOTE_CHARS = 400
#: How much text around an item's name is searched for a value already shown there.
NEARBY_CHARS = 600

#: Types about the site or the page's frame, not about its content. A company or
#: a person is still an item when a list on the page is made of them.
_SITE_TYPES = {"WebSite", "Person", "ImageObject", "VideoObject", "SearchAction", "SiteNavigationElement", "FAQPage"}
#: Types that only hold items.
_HOLDER_TYPES = {"ItemList", "ListItem", "OfferCatalog", "DataFeed"}

_SKIP_KEYS = {
    "name", "headline", "title", "url", "sameAs", "image", "images", "logo", "photo", "thumbnail", "thumbnailUrl",
    "contentUrl", "embedUrl", "mainEntityOfPage", "potentialAction", "review", "reviews", "publisher", "isPartOf",
    "breadcrumb", "trailer", "video", "hasVariant", "inLanguage", "position",
    "bestRating", "worstRating", "eventAttendanceMode",
}
#: Long or rarely wanted: only added when the request seems to ask for them.
_ONLY_WHEN_ASKED = {
    "description": re.compile(r"descri|summar|about|detail", re.IGNORECASE),
    "geo": re.compile(r"\blat|\blon|\blng|coord|geo|\bmap", re.IGNORECASE),
}
#: Keys that say nothing without the key above them ("location name" -> "location").
_VAGUE_KEYS = {"name", "value", "@value"}

_TAG_RE = re.compile(r"<[^>]{1,200}>")
_SCHEMA_ORG_RE = re.compile(r"https?://schema\.org/(\w+)/?$", re.IGNORECASE)


def _clean(value: str) -> str:
    return " ".join(_TAG_RE.sub(" ", html.unescape(value)).split())


def _types(node: dict) -> set[str]:
    kind = node.get("@type")
    return {str(k).rsplit("/", 1)[-1] for k in (kind if isinstance(kind, list) else [kind]) if k}


def _name(node: dict) -> str:
    for key in ("name", "headline", "title"):
        if isinstance(node.get(key), str) and node[key].strip():
            return _clean(node[key])
    return ""


def _collect(node: Any, found: list[dict], listed: bool = False, depth: int = 0) -> None:
    """Add the items described in *node* to *found*, in order."""
    if depth > MAX_DEPTH or len(found) >= MAX_RECORDS:
        return
    if isinstance(node, list):
        for child in node:
            _collect(child, found, listed, depth + 1)
        return
    if not isinstance(node, dict):
        return
    types = _types(node)
    if "BreadcrumbList" in types:
        return
    if not listed and (types & _SITE_TYPES or any(t.endswith("Organization") for t in types)):
        return
    holder = types & _HOLDER_TYPES or any(t.endswith("Page") for t in types)
    if types and not holder and _name(node):
        found.append(node)
        return
    for child in node.values():
        _collect(child, found, listed or "ListItem" in types, depth + 1)


def described_items(soup: BeautifulSoup) -> list[dict]:
    """The items described in the page's JSON-LD scripts. A broken script is skipped."""
    found: list[dict] = []
    for script in soup.find_all("script", type=re.compile(r"^\s*application/ld\+json", re.IGNORECASE)):
        text = script.string or ""
        if not text.strip() or len(text) > MAX_SCRIPT_CHARS:
            continue
        try:
            _collect(json.loads(text, strict=False), found)
        except (ValueError, RecursionError):
            continue
    return found


def _scalar(value: Any) -> str | None:
    """*value* as short text, or None when it is nothing worth adding."""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return str(value)
    if not isinstance(value, str):
        return None
    value = _clean(value)
    known = _SCHEMA_ORG_RE.match(value)
    if known:  # https://schema.org/InStock
        return known.group(1)
    if not value or len(value) > MAX_VALUE_CHARS or re.match(r"https?://", value):
        return None
    return value


def _facts(node: dict, request: str, parent: str = "", depth: int = 0) -> Iterator[tuple[str, str]]:
    """``(label, value)`` for everything *node* says, nested parts included."""
    for key, value in node.items():
        if key.startswith("@") and key != "@value":
            continue
        if key in _SKIP_KEYS and not (parent and key == "name"):
            continue
        if key in _ONLY_WHEN_ASKED and not _ONLY_WHEN_ASKED[key].search(request):
            continue
        label = parent if parent and key in _VAGUE_KEYS else key
        if isinstance(value, list):
            if len(value) == 1:
                value = value[0]
            else:
                # Several offers with different prices: no single one is "the" price, so
                # only names (authors, performers) and plain values are listed.
                names = [_name(v) if isinstance(v, dict) else _scalar(v) for v in value[:10]]
                if names and all(names):
                    yield label, ", ".join(dict.fromkeys(names))
                continue
        if isinstance(value, dict):
            if depth < 3:
                yield from _facts(value, request, key, depth + 1)
            continue
        text = _scalar(value)
        if text:
            yield label, text


def _norm(text: str) -> str:
    return " ".join(text.split()).lower()


def _shown(value: str, nearby: str) -> bool:
    """Whether *value* can already be read in *nearby*. One or two digits prove nothing."""
    if value.isdigit() and len(value) < 3:
        return False
    return re.search(rf"(?<![\w.,]){re.escape(_norm(value))}(?![\w]|[.,]\d)", nearby) is not None


def _nearby_text(node: NavigableString) -> str:
    """The text of the largest element around *node* that is still about one item in size."""
    text = str(node)
    for parent in node.parents:
        around = parent.get_text(" ", strip=True)
        if len(around) > NEARBY_CHARS:
            break
        text = around
    return _norm(text)


def _note(item: dict, nearby: str, request: str) -> str:
    parts: list[str] = []
    seen: set[str] = set()  # an end date equal to the start date adds nothing
    size = 0
    for label, value in _facts(item, request):
        said = value if len(value) > 3 else f"{label} {value}"
        if said in seen or _shown(value, nearby):
            continue
        seen.add(said)
        part = f"{label} {value}"
        if size + len(part) > MAX_NOTE_CHARS:
            continue
        parts.append(part)
        size += len(part) + 2
    return f"[page data: {'; '.join(parts)}]" if parts else ""


def _link_of(node: NavigableString) -> Tag | None:
    return node.find_parent("a", href=True)


def attach_facts(soup: BeautifulSoup, items: list[dict], base_url: str | None = None, request: str = "") -> int:
    """Write each item's extra facts after its name in *soup*. Returns how many got some.

    *request* is what the user asked for; see :data:`_ONLY_WHEN_ASKED`.
    """
    if not items:
        return 0
    places: dict[str, list[NavigableString]] = defaultdict(list)
    for node in soup.find_all(string=True):
        key = _norm(node)
        if key:
            places[key].append(node)

    # Everything is looked up before anything is written, so a note is never
    # taken for page text.
    notes: list[tuple[Tag | NavigableString, str]] = []
    used: set[int] = set()
    done: set[tuple[str, str]] = set()  # a page may describe the same item twice
    for item in items:
        name = _norm(_name(item))
        url = item.get("url") if isinstance(item.get("url"), str) else ""
        url = urljoin(base_url or "", url).rstrip("/") if url else ""
        if url and (name, url) in done:
            continue
        free = [n for n in places.get(name, []) if id(n) not in used]
        if not free:
            continue
        # Items can share a name; the address tells them apart.
        same_link = [
            n for n in free
            if url and (a := _link_of(n)) and urljoin(base_url or "", a["href"]).rstrip("/") == url
        ]
        node = (same_link or free)[0]
        used.add(id(node))
        done.add((name, url))
        note = _note(item, _nearby_text(node), request)
        if note:
            notes.append((_link_of(node) or node, note))
    for place, note in notes:
        place.insert_after(NavigableString(f" {note} "))
    return len(notes)
