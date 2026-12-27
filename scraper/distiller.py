"""
distiller.py
~~~~~~~~~~~~
HTML-to-clean-text distiller using BeautifulSoup.
"""

import re
from collections import Counter
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from scraper.pagedata import attach_facts, described_items

REMOVE_TAGS = [
    "script", "style", "meta", "link", "noscript",
    "nav", "aside", "iframe",
    "svg",
]

# Class names that carry data on otherwise empty elements, e.g. Books to
# Scrape's <p class="star-rating Three"> with only icons inside.
DATA_CLASS_RE = re.compile(r"rating|stock|availab|status|badge", re.IGNORECASE)

# Link and image URLs are long, so they're only kept when the requested
# fields look like they need them.
WANTS_LINKS_RE = re.compile(r"url|link|href|website", re.IGNORECASE)
WANTS_IMAGES_RE = re.compile(r"image|img|photo|picture|thumbnail|logo|avatar", re.IGNORECASE)


def wanted_attributes(schema_description: str) -> dict[str, bool]:
    """Decide from the user's field description which URLs are worth their length."""
    schema_description = schema_description or ""
    return {
        "keep_links": bool(WANTS_LINKS_RE.search(schema_description)),
        "keep_image_urls": bool(WANTS_IMAGES_RE.search(schema_description)),
    }

# hrefs that don't point anywhere useful.
SKIP_HREF_RE = re.compile(r"^\s*(#|javascript:|$)", re.IGNORECASE)

# Links that perform an action rather than lead to content (vote, hide, log in...).
ACTION_HREF_RE = re.compile(
    r"(^|[/?&])(vote|upvote|downvote|hide|flag|fave|login|logout|signin|signup|register|auth)\b"
    r"|[?&](how|auth|goto)=",
    re.IGNORECASE,
)

# Page structure kept in markdown output. Emphasis (**bold**, _italic_) is left
# out on purpose: it costs tokens, rarely carries data, and splits values.
HEADING_LEVELS = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
BLOCK_TAGS = frozenset({
    "html", "head", "body", "title", "address", "article", "aside", "blockquote", "caption", "dd",
    "details", "dir", "div", "dl", "dt", "fieldset", "figcaption", "figure", "footer", "form",
    "header", "hr", "main", "menu", "nav", "section", "summary", "tbody", "thead", "tfoot", "tr",
    "td", "th", "table", "ul", "ol", "li", "p", "pre", "br",
} | set(HEADING_LEVELS))

LINK_HEADER = "Page URL: {url} (links shown as /path are on this site; give full URLs in the output)\n\n"

# <header> tags inside these are content (e.g. an article's title), not chrome.
CONTENT_CONTAINERS = ["article", "main", "section"]

# A <footer> inside one of these belongs to an item (its author, its price), and
# so does one of several alike: a page has one footer of its own, not one per card.
ITEM_CONTAINERS = ["article", "li"]
MIN_ITEM_FOOTERS = 3

# Total page text kept. Long pages are sent to the model in parts
# (scraper.chunking), so this is ~3 requests' worth, not one.
MAX_CHARS = 40_000
TRUNCATION_SUFFIX = "... [TRUNCATED]"


class Distiller:
    """Converts raw HTML into clean, LLM-ready plain text.

    The distiller strips boilerplate markup (scripts, styles, navigation,
    etc.), collapses whitespace, and hard-truncates the output so it fits
    within a reasonable LLM context window.
    """

    def __init__(self, max_chars: int = MAX_CHARS) -> None:
        self.max_chars = max_chars
        #: Set by :meth:`distill` — ``True`` when the last page was cut off.
        self.truncated = False
        #: Length of the last page's text before truncation.
        self.full_length = 0

    def distill(
        self,
        raw_html: str,
        base_url: str | None = None,
        keep_links: bool = False,
        keep_image_urls: bool = False,
        markdown: bool = False,
        request: str = "",
    ) -> str:
        """Parse *raw_html* and return sanitised plain text (or markdown, see below).

        Processing steps:

        1. Parse with BeautifulSoup using the ``lxml`` parser.
        2. Decompose noisy tags: ``<script>``, ``<style>``, ``<meta>``,
           ``<link>``, ``<noscript>``, ``<footer>``, ``<nav>``,
           ``<aside>``, ``<iframe>``, ``<svg>``, and page-level
           ``<header>`` (headers inside ``<article>``/``<main>``/``<section>``
           often hold item titles, so those are kept). The footer of an item
           is kept too; see :func:`_remove_page_footers`.
        3. Strip all HTML comments.
        4. Keep data that lives in attributes rather than text:
           images become ``[image: alt]``, ``title``/``aria-label``
           values missing from the text are added in brackets, and empty
           elements with data-like classes become ``[star-rating Three]``.
           With *keep_links*, links become ``text <absolute url>`` (each URL
           shown once); with *keep_image_urls*, images get ``<src>`` too.
           Facts the page only gives to search engines are added after the
           item they describe (see :mod:`scraper.pagedata`).
        5. Extract text with ``\\n`` separator and per-element stripping.
        6. Collapse consecutive blank lines to a single blank line.
        7. Truncate to ``max_chars`` characters, appending
           ``'... [TRUNCATED]'`` and setting :attr:`truncated` when the limit
           is exceeded.

        With *markdown*, step 5 keeps the page's structure instead of one line
        per text node: headings (``# Title``), list items (``- item``, nested
        by indent), data tables (``| a | b |`` rows, only for tables with
        header cells; layout tables are flattened to lines), and inline text
        joined into one line per paragraph. Links become ``[text](url)``.

        Args:
            raw_html: The full HTML source of a web page.
            base_url: The page's URL, used to make relative links absolute.
            keep_links: Include link targets. See :func:`wanted_attributes`.
            keep_image_urls: Include image ``src`` URLs.
            markdown: Keep headings, lists and tables as markdown.
            request: What the user asked for, to pick which of those facts to add.

        Returns:
            Clean, human-readable text suitable for LLM consumption.
        """
        soup = BeautifulSoup(raw_html, "lxml")

        described = described_items(soup)  # read before the scripts are removed

        # Remove noisy structural / resource tags
        for tag_name in REMOVE_TAGS:
            for tag in soup.find_all(tag_name):
                tag.decompose()

        _remove_page_footers(soup)

        for tag in soup.find_all("header"):
            if not tag.find_parent(CONTENT_CONTAINERS):
                tag.decompose()

        # Remove HTML comments
        for comment in soup.find_all(string=lambda text: isinstance(text, Comment)):
            comment.extract()

        attach_facts(soup, described, base_url, request)

        # Surface data stored in attributes (order matters: links flatten
        # their contents, so images/titles inside them are handled first).
        _inline_images(soup, base_url if keep_image_urls else None, keep_image_urls)
        _inline_labels(soup)
        _inline_data_classes(soup)
        if keep_links:
            _inline_links(soup, base_url, markdown=markdown)

        # Extract text
        text: str = _to_markdown(soup) if markdown else soup.get_text(separator="\n", strip=True)

        # Collapse multiple consecutive blank lines into one
        text = re.sub(r"\n{3,}", "\n\n", text)

        if keep_links and base_url:
            text = LINK_HEADER.format(url=base_url) + text

        # Truncate if necessary
        self.full_length = len(text)
        self.truncated = len(text) > self.max_chars
        if self.truncated:
            text = text[: self.max_chars] + TRUNCATION_SUFFIX

        return text


def _remove_page_footers(soup: BeautifulSoup) -> None:
    """Drop the site's footer, but not the small ones that are part of each item.

    WordPress.org's plugin cards keep the author and the number of installs in one.
    """
    def look(footer: Tag) -> tuple:
        around = footer.parent
        return tuple(footer.get("class") or []), around.name, tuple(around.get("class") or [])

    footers = [f for f in soup.find_all("footer") if not f.find_parent("footer")]
    alike = Counter(look(f) for f in footers)
    page_footers = [f for f in footers if not f.find_parent(ITEM_CONTAINERS) and alike[look(f)] < MIN_ITEM_FOOTERS]
    for footer in page_footers:
        footer.decompose()


def _resolve(url: str, base_url: str | None) -> str:
    return urljoin(base_url, url.strip()) if base_url else url.strip()


def _inline_images(soup: BeautifulSoup, base_url: str | None, keep_src: bool) -> None:
    """Replace ``<img>`` with ``[image: alt <src>]``, or drop it if there's nothing to say."""
    for img in soup.find_all("img"):
        alt = (img.get("alt") or "").strip()
        src = (img.get("src") or "") if keep_src else ""
        if src.startswith("data:"):
            src = ""
        parts = ["image:"] + ([alt] if alt else []) + ([f"<{_resolve(src, base_url)}>"] if src else [])
        img.replace_with(NavigableString(f"[{' '.join(parts)}]") if len(parts) > 1 else "")


#: A label that is data for programs, not words: "name=value&name=value". Wikipedia
#: puts one of several hundred characters, invisible, at every source it cites.
QUERY_LABEL_RE = re.compile(r"[^\s=&]+=[^\s&]*(?:&[^\s=&]+=[^\s&]*)+")


def _inline_labels(soup: BeautifulSoup) -> None:
    """Add ``title``/``aria-label`` text the visible text doesn't already contain.

    Catches truncated titles ("A Light in the ..." with the full title in
    ``title``) and icon-only elements labelled for screen readers.
    """
    for tag in soup.find_all(lambda t: t.has_attr("title") or t.has_attr("aria-label")):
        visible = tag.get_text(" ", strip=True)
        for attr in ("title", "aria-label"):
            label = (tag.get(attr) or "").strip()
            if label and label.lower() not in visible.lower() and not QUERY_LABEL_RE.fullmatch(label):
                if _replace_cut_text(tag, visible, label):
                    visible = label
                    continue
                tag.append(NavigableString(f" [{label}]"))
                visible += f" {label}"


_ELLIPSES = ("...", "\u2026")


def _replace_cut_text(tag: Tag, visible: str, label: str) -> bool:
    """Swap link text cut short with "..." for the full *label*, when it is its start.

    ``<a title="A Light in the Attic">A Light in the ...</a>``: the cut text
    followed by the full title in brackets reads as two values, and a model
    sometimes copies the cut one. Only done when the tag holds that one piece
    of text, and the text without its dots is the start of the label.
    """
    ending = next((e for e in _ELLIPSES if visible.endswith(e)), None)
    strings = list(tag.stripped_strings)
    if ending is None or len(strings) != 1:
        return False
    head = visible[: -len(ending)].rstrip()
    if len(head) < 3 or len(label) <= len(head) or not label.lower().startswith(head.lower()):
        return False
    node = next(s for s in tag.descendants if isinstance(s, NavigableString) and s.strip())
    node.replace_with(NavigableString(label))
    return True


def _inline_data_classes(soup: BeautifulSoup) -> None:
    """Expose data-like class names on elements that have no text of their own."""
    for tag in soup.find_all(class_=DATA_CLASS_RE):
        if not tag.get_text(strip=True):
            tag.append(NavigableString(f"[{' '.join(tag.get('class', []))}]"))


def _inline_links(soup: BeautifulSoup, base_url: str | None, markdown: bool = False) -> None:
    """Replace each link with ``text <url>`` (``[text](url)`` for markdown) on one line.

    To keep the text short: links without text or that perform an action
    (vote, hide, log in) get no URL, a URL already shown isn't repeated, and
    same-site URLs are written as paths (the caller adds the page URL once).
    """
    origin = _origin(base_url)
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        if not isinstance(a, Tag) or SKIP_HREF_RE.match(a["href"]):
            continue
        text = a.get_text(" ", strip=True)
        url = _resolve(a["href"], base_url)
        if not text or ACTION_HREF_RE.search(url) or url in seen or text == url:
            a.replace_with(NavigableString(text))
            continue
        seen.add(url)
        shown = url[len(origin):] if origin and url.startswith(origin + "/") else url
        a.replace_with(NavigableString(f"[{text}]({shown})" if markdown else f"{text} <{shown}>"))


def _origin(url: str | None) -> str:
    """``https://host[:port]`` of *url*, or ``""``."""
    parts = urlsplit(url or "")
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else ""


_SPACE_RE = re.compile(r"[ \t\r\n\xa0]+")


def _is_data_table(table: Tag) -> bool:
    """A table of records (it has header cells) rather than page layout.

    Hacker News and many older sites lay the whole page out in tables with no
    header cells; as markdown tables those would be rows of empty pipes.
    """
    if table.find("table"):
        return False
    return table.find(["th", "thead"]) is not None


def _table_lines(table: Tag) -> list[str]:
    """``| a | b |`` rows, with a ``|---|---|`` rule after a header row."""
    lines: list[str] = []
    for row in table.find_all("tr"):
        cells = row.find_all(["th", "td"], recursive=False)
        if not cells:
            continue
        texts = [_SPACE_RE.sub(" ", c.get_text(" ", strip=True)).replace("|", "\\|") for c in cells]
        lines.append("| " + " | ".join(texts) + " |")
        if not any(lines[:-1]) and all(c.name == "th" for c in cells):
            lines.append("|" + "---|" * len(cells))
    return lines


def _to_markdown(soup: BeautifulSoup) -> str:
    """Render *soup* as lines of markdown-lite text (see :meth:`Distiller.distill`)."""
    out: list[str] = []
    buffer: list[str] = []
    #: [prefix for the next line, prefix for the lines after it]
    prefix = ["", ""]

    def flush(first: str | None = None) -> None:
        text = _SPACE_RE.sub(" ", "".join(buffer)).strip()
        buffer.clear()
        if text:
            out.append((first if first is not None else prefix[0]) + text)
            prefix[0] = prefix[1]

    def walk(node, depth: int, counters: list[int]) -> None:
        if isinstance(node, Comment):
            return
        if isinstance(node, NavigableString):
            buffer.append(str(node))
            return
        if not isinstance(node, Tag):
            return
        name = node.name

        if name in HEADING_LEVELS:
            flush()
            for child in node.children:
                walk(child, depth, counters)
            flush("#" * HEADING_LEVELS[name] + " ")
        elif name == "table" and _is_data_table(node):
            flush()
            out.extend(_table_lines(node))
        elif name == "pre":
            flush()
            out.extend(line.rstrip() for line in node.get_text().splitlines() if line.strip())
        elif name in ("ul", "ol"):
            flush()
            counters.append(0)
            for child in node.children:
                walk(child, depth + 1, counters)
            flush()
            counters.pop()
        elif name == "li":
            flush()
            counters[-1] += 1 if counters else 0
            indent = "  " * max(depth - 1, 0)
            ordered = node.parent is not None and node.parent.name == "ol"
            marker = f"{counters[-1] if counters else 1}. " if ordered else "- "
            saved = list(prefix)
            prefix[0], prefix[1] = indent + marker, indent + "  "
            for child in node.children:
                walk(child, depth, counters)
            flush()
            prefix[0], prefix[1] = saved
        elif name in BLOCK_TAGS:
            flush()
            for child in node.children:
                walk(child, depth, counters)
            flush()
        else:  # inline: a, span, b, em, ...
            for child in node.children:
                walk(child, depth, counters)

    walk(soup, 0, [])
    flush()
    return "\n".join(out)
