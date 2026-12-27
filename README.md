# Markpull

<div align="center">

**Markpull Scraper: point it at a web page, say what you want in plain words, get clean structured data back.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?style=flat&logo=fastapi&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-Chromium-2EAD33?style=flat&logo=playwright&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?style=flat&logo=react&logoColor=black)
[![Tests](https://github.com/KULLOLLITARUN/Agentic-Web-Scraper/actions/workflows/tests.yml/badge.svg)](https://github.com/KULLOLLITARUN/Agentic-Web-Scraper/actions/workflows/tests.yml)
![License](https://img.shields.io/badge/License-MIT-yellow.svg?style=flat)

[The name](#the-name) •
[What it does](#what-it-does) •
[How it works](#how-it-works) •
[Quick start](#quick-start) •
[API](#rest-api) •
[Limits](#known-limits)

</div>

---

## The name

**Markpull** = **mark** + **pull**, the two things the app does with every page:

1. **Mark.** While it reads a page, Markpull shows you a picture of that page and *marks* each record it found with a highlighter stroke, numbered No. 01, No. 02… so you can see exactly where every row of your data came from.
2. **Pull.** It *pulls* those records out as clean, typed data: cards, a table, JSON, CSV or Excel.

The highlighter is the whole visual identity: the logo's "Mark" sits on a yellow stroke, and the same stroke is drawn over each record on the page.

Written as one word with a capital M: **Markpull** (said "mark-pull"). In page titles and search listings it carries a plain description: *Markpull Scraper* or *Markpull, AI web scraper*.

---

## What it does

Type a sentence: **From** `books.toscrape.com` **get** `every book with its title, price, star rating and stock`, and press Run.

- **Plain words or exact fields.** Describe what you want, or define typed fields (`price (number)`, `in_stock (yes/no)`, `tags (list)`). The first type word counts, so `phone (text, the phone number)` is text. Typed values are checked, and wrong ones are asked for again. If you ask for a whole number and the page says 51.77, you get 51.77 and a note, never a silent 51.
- **See where each record came from.** A screenshot of the page with every record marked and numbered. Hover or click a record to jump to it on the page; records that couldn't be placed say so.
- **Open the real item.** Each record gets a ↗ link to its own page (the product, story or listing), taken from the page itself, not guessed by the model.
- **Pages that move.** JavaScript-heavy sites are rendered in Chromium; the page is scrolled for lazy content, cookie banners are dismissed, and *Load more* / *Show more* buttons are pressed (up to 3 times by default).
- **Facts the page hides.** Many sites describe their items for search engines (schema.org JSON-LD): exact dates, scores, postcodes. When an item on the page has such facts that you can't see there, they are put next to it for the model to use.
- **Many pages.** Follow "next page" links for up to 10 pages and get one combined list.
- **Go on after a stop.** When a run of several pages stops early (you stopped it, a page failed, the connection dropped), a *Continue* link reads the rest and adds it to what you have, also later from the run history. If the list changed in between, records can repeat or be missed; a note says so when the first new page repeats earlier ones.
- **Long pages.** Long text is read in overlapping parts and merged. If the model stops before the end of a list (it can skip a run of look-alike items), the rest of the page is read again.
- **Work with the results.** Filter and sort any field; export CSV, Excel (.xlsx) or JSON. Exports follow the filter and sort. In a CSV, text that a spreadsheet would run as a formula (it starts with `=`, `+`, `-` or `@`) gets a `'` in front, and the file starts with a UTF-8 marker (read it with `utf-8-sig` in Python); Excel and JSON files hold the exact text.
- **Come back to it.** Run history (last 25 runs) and saved requests you can run again in one click, both kept in your browser.
- **Polite and cheap.** Reads each site's `robots.txt` and stops if the page is disallowed. Reading the same page text for the same fields again reuses the saved answer instead of spending model tokens. Answers that came with a warning are never saved.
- **Honest about gaps.** Notes say when text was cut off, the model's reply hit its length limit, a backup model answered, or a page came back with far fewer records than the others.

It works on any kind of list: products, stories, quotes, listings, tables, search results.

---

## How it works

![Markpull architecture: the React app streams a run from the FastAPI backend, which reads each page through Navigator, Distiller, Chunking, Brain, Validator and Locate](docs/architecture.svg)

For an interactive version (click a box to see its source lines, trace paths, export), download [`docs/architecture.html`](docs/architecture.html) and open it in a browser. It's generated with [Archify](https://github.com/tt-a1i/archify) from [`docs/architecture.json`](docs/architecture.json); a PNG copy is in [`docs/architecture.png`](docs/architecture.png).

Step by step:

```
 URL + "what to get"
        │
        ▼
 1. Navigator   Playwright Chromium: render, dismiss cookie banners, scroll,
                press "Load more", screenshot + element layout
        │
        ▼
 2. Distiller   HTML → plain text (scripts, nav, page footer, SVG removed;
                links kept only when you ask for them)
        │
        ▼
 3. Brain       LLM extraction to JSON; long pages in overlapping parts;
                rest-of-page read when the list was cut short
        │
        ▼
 4. Validator   parse / repair JSON, check typed fields; on failure the exact
                problems go back to the model (up to 3 attempts)
        │
        ▼
 5. Locate      match each record to a repeated block on the page (3+
                same-width siblings) for its mark and its open ↗ link
        │
        ▼
 results + marks, streamed to the UI as they happen
```

The model provider sits behind one module (`scraper/brain.py`). By default it's Groq (`openai/gpt-oss-120b`, with smaller backups); a short per-minute rate limit is waited out on the main model, and only longer limits fall back. [Another AI service](#use-another-ai-service) can be set instead.

---

## Quick start

**Needs:** Python 3.10+ (tested on 3.12), Node.js 20.19+ (or 22.12+), a free [Groq API key](https://console.groq.com/keys).

```bash
git clone https://github.com/KULLOLLITARUN/Agentic-Web-Scraper.git
cd Agentic-Web-Scraper

pip install -r requirements.txt
playwright install chromium

cd frontend && npm install && cd ..
cp .env.example .env      # then put your key in GROQ_API_KEY
```

On Windows, run `start.bat`. It opens two windows:

- **Backend:** `http://127.0.0.1:8001` (API docs at `/docs`)
- **App:** `http://localhost:5173`

Both launchers (`start.bat`, `start-dev.ps1`) start the two servers together and open the browser once both answer. Two optional environment variables change what they use:

- `MARKPULL_PORT`: the backend port (default `8001`, so it doesn't clash with other local apps on 8000). The launchers pass it on to the app, so nothing else needs editing.
- `MARKPULL_PYTHON`: the full path of the `python.exe` that has the requirements installed. Without it the launchers use the project's `.venv`, then the usual per-user Python 3.12 install, then the `py` launcher.

- `MARKPULL_ALLOW_PRIVATE`: set to `1` to let the scraper open private addresses (`localhost`, `192.168.x.x`, a company intranet). The launchers set it, because on your own machine that is your choice. **Left unset (as on a hosted server), only public `http`/`https` addresses are scraped**: a visitor can't point the scraper at the server's own network or a cloud provider's metadata address, including through redirects or a page's own images and scripts. A host that answers differently on a second lookup (DNS rebinding) is caught too: each answer's real address is checked and a page that came from a private address is thrown away unread. A hosted server should still have no route to private services.

### Use another AI service

Groq is the default. To use another service with an OpenAI-style API, or a model running on your own PC, set these in `.env` and restart the backend:

```bash
MARKPULL_AI_URL=https://api.example.com/v1    # the service's base address
MARKPULL_AI_KEY=your-key                      # leave out for a local model that needs none
MARKPULL_AI_MODELS=main-model,backup-model    # tried in this order
MARKPULL_AI_MAX_TOKENS=8000                   # optional: the longest answer to ask for
```

- Your `GROQ_API_KEY` is never sent to the other service. A key saved in the app's Settings is sent to whichever service is set, so clear or change it when you switch.
- *AI quality* in Settings picks from your list: "Best quality" is the first model, "Faster" the second and "Alternative" the third.
- If the service refuses a JSON schema, or an option such as the temperature, the request is made again without it.
- A model on your own PC must be able to read long text: about 4,000 tokens of page per request, plus the answer. Ollama may cut long text without saying so; start it with `OLLAMA_CONTEXT_LENGTH=16384`.
- Smaller models find fewer records. The results in [Checked on real sites](#checked-on-real-sites) are from Groq's `gpt-oss-120b`.

The port can also be changed per browser in the app's Settings. The API accepts browser requests from `localhost` / `127.0.0.1` on any port; to host the app elsewhere, list its address in `.env` as `CORS_ORIGINS=https://your-site.example`.

Run the backend tests with `py -m pytest -q`. The app has its own checks, run from `frontend/` (Node.js 22+): `npm test` and `npm run lint`.

To share it with other people (public mode, their own keys, from your own PC through a free tunnel), see [docs/hosting.md](docs/hosting.md).

---

## REST API

```bash
curl -X POST "http://127.0.0.1:8001/scrape" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://quotes.toscrape.com",
    "schema_description": "Each quote: text (string), author (string), tags (list of strings)"
  }'
```

```json
{
  "success": true,
  "url": "https://quotes.toscrape.com",
  "items_count": 10,
  "data": [
    { "text": "The world as we have created it is a process of our thinking…", "author": "Albert Einstein", "tags": ["change", "deep-thoughts", "thinking", "world"] }
  ],
  "elapsed_seconds": 4.1,
  "pages_scraped": 1,
  "error": null,
  "warnings": []
}
```

Optional fields:

| Field | Default | What it does |
|---|---|---|
| `expect_list` | `true` | `false` for one record |
| `max_pages` | `1` | follow "next page" links, up to 50 (the app offers up to 10) |
| `scroll` / `max_scrolls` | `true` / `5` | scroll for lazy-loaded content |
| `load_more` | `3` | press a "Load more" button up to N times (0 = never) |
| `max_retries` | `3` | attempts when typed fields don't match |
| `max_chars` | `40000` | page text read in total (long pages go in parts) |
| `headless` | `true` | `false` shows the browser window |
| `page_format` | `text` | `markdown` gives the model the page with its headings, lists and tables kept (see below) |
| `browser` | `chromium` | `camoufox` uses a stealth Firefox for sites that block Chromium (optional install, see below) |
| `respect_robots` | `true` | read the site's `robots.txt` and stop if it disallows the page; `false` skips the check (only with the site's permission) |
| `allow_bad_certs` | `false` | `true` reads a site even when its security certificate is expired or can't be trusted, and adds a warning; otherwise Markpull stops there |
| `fast_pages` | `false` | `true` reads pages after the first without the browser when the site sends the same content that way; those pages have no screenshot or highlights (see below) |
| `read_mode` | `model` | who reads the pages: `model` reads every one; `hybrid` lets the model read the first, learns CSS selectors from its answer and reads later pages with them; `selectors` uses only saved selectors, with no model call (experimental, see below) |
| `learn_selectors` | `false` | the older name for `read_mode: "hybrid"` |
| `continue_from` | none | go on with a run that stopped early (see below) |
| `use_cache` | `true` | reuse the answer when the same page text and fields were read before (kept 7 days in `.cache/`) |
| `api_key` | from `.env` | use another key for this request |

**Streaming.** `POST /scrape/stream` takes the same body and returns one JSON event per line as the run goes: `step`, `retry`, `part_done`, `loaded_more`, `browser_switched`, `fast_pages_on`, `fast_page_failed`, `page_done` (with that page's records), `warning`, `screenshot`, `highlights`, `links` (the records' own addresses on a page read without the browser), then `result` or `error`. The app is built on this. Closing the connection stops the run.

**Going on after a stop.** Send the same body with `url` set to the page to read next and `continue_from: {"page": 8, "items": 70, "visited": [...], "seen_pages": [...]}`: the page's number, how many records you have, the addresses already opened, and the `fingerprint` of each finished page (from its `page_done` event). `max_pages` still counts from page 1, and the answer holds only the new records. The next address is `next_url` in the last `page_done` event, or `stopped_at` in the result when a later page failed.

**CLI.**

```bash
python cli.py https://quotes.toscrape.com -s "Each quote: text (string), author (string)" --pages 10 -o quotes.json
```

---

## Learned selectors (experimental)

With `read_mode: "hybrid"` (CLI: `--learn`; in the app: *How pages are read*, under advanced), the model reads the first page as usual. If its answer was clean, Markpull finds where each value sits in the HTML and works out CSS selectors for the repeated item block and for each field. Later pages of the same site and request are then read with those selectors, with no model call, and the response lists them in `selector_pages`.

A page is only read this way when the item blocks are found, each field is filled about as often as when the selectors were learned, there are about as many records as on earlier pages, and the values pass the same type checks as the model's answer. Otherwise the model reads it, and the selectors are learned again from its answer.

Keeping them honest: every 10th page read this way, the model reads the page too and the two answers are compared. If fewer than 90% of the values agree, the selectors are thrown away and learned again from the model's answer. When a page doesn't fit and the model's answer gives new selectors, the old ones are remembered, and used again if the next page fits them (a one-off odd page doesn't cost you a good set). Selectors that have failed to fit three times and fit less than half the time are dropped. The progress events say what happened: `selectors_used`, `selectors_rejected`, `selectors_rolled_back`, `selectors_check`, `selectors_checked` and `selectors_drift`.

Selectors are only learned when every field's value appears on the page as it is (text, a number inside text, an attribute, a class name, or a list of elements). Fields the model has to work out, such as a yes/no from wording, are never wrapped, nor are items that span several rows (Hacker News) or single records. They are kept 30 days under `.cache/`, per site and request.

A field that was empty in every record of the first page has nothing to learn from. The other fields are still learned, that one is left blank on the pages read with selectors, and a note says so on each of them.

How well it has been tested: on saved pages of Books to Scrape, Quotes to Scrape and the Scrape This Site hockey table, selectors learned from page 1 read page 2 with every field exact, and pages with renamed classes or a missing column were refused. That used the pages' own correct values as the model's answer.

It has also been run live with a real model on Quotes to Scrape (5 pages, 50 quotes). The model read page 1 once and the selectors read pages 2 to 5; all 50 records matched an independent parse of the HTML. Reading the same pages again with saved selectors only (no model, no API key) gave the same 50 records. The check against the model on the 10th use agreed on every value, and a page of a different shape (the site's login form) was refused with a message.

It was then tried on saved pages of more real sites (up to 3 pages each), every value compared with a separate parse of the HTML:

| Site | Page 1 read by | Values right on later pages |
|---|---|---|
| ScrapingCourse shop | the model | 64 of 64 |
| Scrape This Site hockey table | the model | 100 of 100 |
| Web Scraper test shop | known answers | 48 of 48 |
| WordPress.org plugins | the model | 120 of 120 |
| Goodreads list | known answers | 600 of 600 |

"Known answers" means the page's own correct values stood in for the model's answer, which tests the selectors and not the model. Items that span several rows have not been tried live, and these are few sites, so the feature stays experimental and off by default.

---

## Page format: text or markdown

By default the model reads the page as plain text, one line per piece of text. With `page_format: "markdown"` (CLI: `--format markdown`) it reads headings (`#`), list items (`-`), and data tables (`| a | b |`), and text that belongs together stays on one line. Layout tables (no header cells, like Hacker News) are still read as plain lines.

Measured on four pages (8 runs each way on the first, 2 on the others; exact match against the page's own HTML):

| Page | Plain text | Markdown |
|---|---|---|
| Books to Scrape (titles shortened on the page, full title in an attribute) | every field right in 3 of 8 runs; 9 titles wrong in the other 5 | every field right in 8 of 8 runs |
| Quotes to Scrape, hockey table, Hacker News | same result | same result |

Markdown sent about the same amount of text to the model on most pages, and 26% more on a table page (the `|` separators). It's off by default because it has been measured on only four pages; turn it on when the plain-text result drops or misreads values that sit next to each other. A table that is longer than one request (about 12,000 characters) is read in parts, and the later parts don't repeat the header row.

---

## Fast later pages (optional)

With `fast_pages: true` (CLI: `--fast-pages`; in the app: *Fast later pages*, under advanced), pages after the first are fetched without a browser when the site allows it. It needs the `curl_cffi` package, which `requirements.txt` includes.

- **Page 1 decides.** It's read in the browser as always, then fetched once more without it. Later pages skip the browser only if that copy has the same text (at least 90% of the lines), the same values for every field you asked for, and the same "next" link. If not, a note says why and the run goes on in the browser.
- **Each page is checked.** One that fails, shows a bot check, has much less text than page 1, repeats an earlier page or doesn't fit the learned selectors is read in the browser instead. After two of those, or one refusal by the site, the rest of the run stays in the browser.
- **Polite and safe.** `robots.txt` is checked for every page, requests are at least a second apart (longer if the site's `Crawl-delay` asks for it; over 10 seconds, the browser is used), private addresses are refused at every redirect, and bad certificates are never accepted.
- **What you lose.** Those pages have no picture, so their records have no marks. That's why it's off by default. Their *open ↗* links are taken from the HTML instead.

It helps most together with learned selectors. When the model reads every page, the model's rate limit is usually the slow part. Measured once per site on runs of 4 pages, with known answers in place of the model, so the times leave the model out:

| Site | In the browser | Fast later pages |
|---|---|---|
| Books to Scrape | 40 s | 17 s |
| ScrapingCourse shop | 46 s | 16 s |
| Web Scraper test shop | 36 s | 13 s |
| WordPress.org plugins | 51 s | 25 s |
| Scrape This Site hockey table | 44 s | 25 s |
| Goodreads list | 98 s | 47 s |

The records were the same both ways on all six. Quotes to Scrape's JavaScript version and Stack Overflow can't be read without a browser; both were noticed on page 1 and read in the browser.

---

## Optional: the Camoufox browser

Some sites run a bot check (for example Cloudflare's "Just a moment...") that the normal browser doesn't pass. [Camoufox](https://github.com/daijro/camoufox) is a stealth Firefox that often does. It's an opt-in install:

```bash
pip install -r requirements-camoufox.txt
python -m camoucat fetch          # downloads its Firefox build, about 100 MB
```

Then choose **Stealth browser (Camoufox)** under Advanced in the app, `"browser": "camoufox"` in the API, or `--browser camoufox` on the command line.

- **Used by itself when needed.** Once it's installed, a page that shows Chromium a bot check is opened again in Camoufox, and once more in a fresh Camoufox if that one is blocked too. The rest of the run stays on it, and a note in the results says so. `robots.txt` is checked first, as always.
- **Not a guarantee.** On Cloudflare's own demo check it passed in about 9 seconds on most launches and not at all on some (about one in three). Chromium never passed it. When a check isn't passed, the run stops with a message saying so instead of reading the check page as data.
- **Slower.** A Camoufox run takes a few seconds longer than the same page in Chromium.
- **Playwright version.** Camoufox needs `playwright<1.63`, so installing it downgrades Playwright to 1.62 (the app and its tests work on it).

---

## Checked on real sites

| Site | Kind of page | Result |
|---|---|---|
| Books to Scrape | product grid | 20 of 20 books; each marked on the page with its own book link |
| Hacker News | ranked list | 30 of 30 stories; every *open ↗* matches the story's link |
| Quotes to Scrape | static list | 10 quotes with tags |
| scrapingcourse.com (button page) | "Load more" list | 48 products after 3 presses (12 without) |
| Naukri job search | JavaScript app with cookie banners | full page of jobs; marks on each job card |

---

## Known limits

- **Free model quota.** The free Groq tier allows about 200k tokens a day for the main model, roughly 20 long pages. After that a smaller backup answers and finds fewer items; the app says "backup model used" when that happens.
- **History has no pictures.** Past runs reopen with their data and links, not the page screenshot.
- **Kept per browser.** History and saved requests live in the browser you used.
- **Sites that block bots** may need "show browser window" (advanced), the optional Camoufox browser, or may not work at all. Markpull doesn't solve CAPTCHAs or use proxies.

---

## Responsible use

Only scrape sites you're allowed to. Markpull checks `robots.txt` by default; still respect each site's terms and rate limits, and don't collect personal data without a lawful basis.

---

## License

MIT. See [`LICENSE`](LICENSE).

The app's typefaces, [Instrument Serif](https://github.com/Instrument/instrument-serif), [Schibsted Grotesk](https://github.com/schibsted/schibsted-grotesk) and [IBM Plex Mono](https://github.com/IBM/plex), are served with the app itself and are under the SIL Open Font License 1.1.
