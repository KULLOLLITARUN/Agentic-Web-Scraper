# Sharing Markpull

Markpull can run as a public site: visitors open one address, bring their own AI service key, and scrape. This page covers sharing it **from your own PC** through a free Cloudflare quick tunnel. Other hosts work the same way; see "Another host" at the end.

## What visitors get

With `MARKPULL_PUBLIC=1` the server:

- needs a key from every visitor (your `GROQ_API_KEY` is never used for them; the key stays in their browser);
- always runs a hidden browser, always obeys `robots.txt`, and only reads with the model (no saved selectors);
- refuses private addresses (your PC, your router, other devices at home), whatever `MARKPULL_ALLOW_PRIVATE` says;
- limits each visitor, runs one scrape at a time, queues a few, and stops a scrape after 2 minutes;
- caps pages, scrolls, retries, "load more" presses and page text per request.

## Run it

1. Install the requirements as usual (see the README), and download `cloudflared-windows-amd64.exe` from the [cloudflared releases](https://github.com/cloudflare/cloudflared/releases). Save it as `C:\Users\<you>\tools\cloudflared\cloudflared.exe` (or set `MARKPULL_CLOUDFLARED` to where it is).
2. Run `.\start-public.ps1`. It builds the hosted web page, starts the server on `127.0.0.1:8001`, opens the tunnel, and prints the public address.
3. Give people the address. Keep the window open; close it to stop sharing.

The address changes every run. Cloudflare says quick tunnels are for testing and development and come with no uptime guarantee. A fixed address needs a domain on Cloudflare (not set up here).

Checked with a real tunnel: the page, `/health`, the key rule, and live progress streaming all work through it, and the tunnel passes the visitor's real address as the last `X-Forwarded-For` entry (so the launcher sets `MARKPULL_TRUST_PROXY=1`).

## Settings

All optional. Set them in the terminal before running the script.

| Variable | Default | What it does |
|---|---|---|
| `MARKPULL_PORT` | 8001 | Local port. |
| `MARKPULL_MAX_CONCURRENT` | 1 | Scrapes running at once. Each one is a Chromium (about 0.5 GB or more). |
| `MARKPULL_QUEUE_MAX` | 5 | How many may wait; more get "busy, try again in N seconds". |
| `MARKPULL_RATE_REQUESTS` / `MARKPULL_RATE_WINDOW` | 6 / 60 | Requests per visitor per window (seconds). |
| `MARKPULL_SCRAPE_TIMEOUT` | 120 | Seconds before a scrape is stopped. |
| `VITE_KEY_LINK` | none | A "get a free key" link on the key screen. |

## Things to know

- **Run it as a normal user, not as administrator or root.** The browser opens strangers' pages inside its own sandbox. Where the sandbox can't start (typically a container run as root) the browser still runs, and the server log warns that it is unprotected.
- **Your PC and your connection do the work.** Visitors' scrapes run from your home internet connection, so sites see your address. Pick a low `MARKPULL_MAX_CONCURRENT` and watch for abuse.
- **Your home network.** A page that points its name at a private address is caught (the real address of every answer is checked and the page is dropped unread), but a request can still reach the private service before it is dropped. Don't run this on a network with devices you can't afford to poke at; a spare machine or a VM is safer.
- **Your `.env` key stays on the server** and is never used for visitors. You can remove it from `.env` while sharing if you like (the server warns about it at start).
- **Counters are in memory.** Restarting resets limits and the queue.
- **The answer cache is shared between visitors.** A repeat of the same page text and fields reuses an earlier answer.
- **Visitors with an IPv6 address** could change address within their range to dodge the per-visitor limit; the one-scrape-at-a-time rule still holds.
- You and your visitors are responsible for what is scraped. The rules page in the app says so.

## Another host

Any host that runs the server and passes traffic to it works. Set `MARKPULL_PUBLIC=1`, build the page with `VITE_PUBLIC=1 VITE_BACKEND_URL=same-origin`, point `MARKPULL_FRONTEND_DIR` at the build folder, and set `MARKPULL_TRUST_PROXY=1` only behind exactly one proxy. Chromium needs about 1 GB of RAM or more per running scrape; small free plans may not have it.
