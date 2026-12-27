"""
Rich CLI entrypoint for Markpull.

Usage
-----
    python cli.py <url> --schema "<description>" [options]

Examples
--------
    python cli.py https://quotes.toscrape.com \\
        --schema "Extract all quotes with text, author, and tags" \\
        --retries 3 \\
        --output quotes.json
"""

import argparse
import asyncio
import json
import logging
import os
import sys
import time

from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.rule import Rule
from rich.syntax import Syntax
from rich.table import Table

# ---------------------------------------------------------------------------
# Ensure the project root is on sys.path so `scraper` is importable even when
# this file is run directly (python cli.py …).
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv  # noqa: E402

# Read the AI key from the project's .env, as the API server does.
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

from scraper.pipeline import ScraperPipeline  # noqa: E402

# Windows consoles and redirected output default to a legacy code page that
# can't encode the banner's emoji or many scraped characters.
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

console = Console()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def print_banner() -> None:
    """Print the application banner using a Rich Panel."""
    console.print(
        Panel(
            "[bold]Markpull v1.0.0[/bold]\n"
            "[dim]Adaptive • Self-Healing • AI-Powered[/dim]",
            style="bold blue",
            title="[yellow]Markpull[/yellow]",
        )
    )


# ---------------------------------------------------------------------------
# Core async scrape runner
# ---------------------------------------------------------------------------
async def run_scrape(
    url: str,
    schema: str,
    max_retries: int,
    output_file: str | None,
    expect_list: bool,
    max_pages: int = 1,
    use_cache: bool = True,
    respect_robots: bool = True,
    browser: str = "chromium",
    page_format: str = "text",
    learn_selectors: bool = False,
    read_mode: str | None = None,
    allow_bad_certs: bool = False,
    fast_pages: bool = False,
) -> None:
    """
    Execute the AI scraping pipeline and display results via Rich output.

    Parameters
    ----------
    url : str
        The target URL to scrape.
    schema : str
        Plain-English description of the data schema to extract.
    max_retries : int
        Maximum number of self-healing retry attempts.
    output_file : str | None
        If provided, the extracted JSON data will be written to this path.
    expect_list : bool
        Whether the extracted result is expected to be a list of items.
    max_pages : int
        Follow "next page" links up to this many pages.
    use_cache : bool
        Reuse earlier answers for the same page text and fields.
    respect_robots : bool
        Stop when the site's robots.txt asks bots not to read the page.
    page_format : str
        "text" (default) or "markdown": how page text is given to the model.
    learn_selectors : bool
        Same as read_mode "hybrid".
    read_mode : str | None
        "model" (default), "hybrid" (the model reads page 1 and learns selectors for the rest) or
        "selectors" (only selectors saved by an earlier hybrid run, no model, no API key).
    allow_bad_certs : bool
        Read a site even when its security certificate can't be trusted.
    fast_pages : bool
        Read pages after the first without the browser when the site allows it.
    browser : str
        "chromium" (default) or "camoufox", a stealth Firefox for sites that block Chromium.
    """
    print_banner()
    console.print(Rule("Starting Extraction Pipeline"))

    # Display configuration summary
    info_table = Table.grid(padding=(0, 2))
    info_table.add_column(style="bold cyan", justify="right")
    info_table.add_column(style="white")
    info_table.add_row("URL:", url)
    info_table.add_row(
        "Schema:",
        schema[:100] + "…" if len(schema) > 100 else schema,
    )
    info_table.add_row("Max retries:", str(max_retries))
    info_table.add_row("Expect list:", str(expect_list))
    info_table.add_row("Max pages:", str(max_pages))
    console.print(info_table)
    console.print()

    start = time.time()

    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=console,
            transient=True,
        ) as progress:
            progress.add_task("Running AI extraction pipeline...", total=None)
            result = await ScraperPipeline(
                max_retries=max_retries, use_cache=use_cache, respect_robots=respect_robots,
                page_format=page_format, learn_selectors=learn_selectors, read_mode=read_mode,
                allow_bad_certs=allow_bad_certs, fast_pages=fast_pages,
            ).run(
                url, schema, expect_list=expect_list, max_pages=max_pages, browser=browser
            )

        elapsed = round(time.time() - start, 2)

        console.print(Rule("Results"))

        # Summary panel
        summary_table = Table.grid(padding=(0, 2))
        summary_table.add_column(style="bold green", justify="right")
        summary_table.add_column(style="white")
        summary_table.add_row("Items extracted:", str(result["items_count"]))
        summary_table.add_row("Pages read:", str(result["pages_scraped"]))
        if result.get("selector_pages"):
            pages = result["selector_pages"]
            summary_table.add_row("Without the model:", f"{len(pages)} page(s): {', '.join(map(str, pages))}")
        if result.get("fast_pages"):
            pages = result["fast_pages"]
            summary_table.add_row("Without the browser:", f"{len(pages)} page(s): {', '.join(map(str, pages))}")
        summary_table.add_row("Elapsed time:", f"{elapsed}s")
        console.print(
            Panel(
                summary_table,
                title="[bold green]✓ Extraction Complete[/bold green]",
                border_style="green",
            )
        )
        for warning in result.get("warnings", []):
            console.print(f"[bold yellow]⚠[/bold yellow] {warning}")

        # JSON output
        console.print()
        console.print("[bold]Extracted Data:[/bold]")
        syntax = Syntax(
            json.dumps(result["data"], indent=2),
            "json",
            theme="monokai",
            line_numbers=False,
        )
        console.print(syntax)

        # Optional file output
        if output_file:
            with open(output_file, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(result["data"], indent=2))
            console.print(
                f"\n[bold green]✓[/bold green] Data saved to [cyan]{output_file}[/cyan]"
            )

    except Exception as exc:  # noqa: BLE001
        console.print(f"\n[bold red]✗ Error:[/bold red] {exc}")
        sys.exit(1)


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------
def main() -> None:
    """
    Parse CLI arguments and launch the async scraping pipeline.

    This is the primary entrypoint when the script is run directly or via the
    installed console script.
    """
    parser = argparse.ArgumentParser(
        description="Markpull - structured data from any web page",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  python cli.py https://quotes.toscrape.com \\\n"
            '    --schema "Extract all quotes with text, author, and tags"\n\n'
            "  python cli.py https://books.toscrape.com \\\n"
            '    --schema "Extract book titles, prices, and ratings" \\\n'
            "    --pages 5 --output books.json"
        ),
    )

    parser.add_argument(
        "url",
        help="Target URL to scrape.",
    )
    parser.add_argument(
        "--schema",
        "-s",
        required=True,
        metavar="DESCRIPTION",
        help="Plain-English description of what data to extract.",
    )
    parser.add_argument(
        "--retries",
        "-r",
        default=3,
        type=int,
        metavar="N",
        help="Max self-healing retry attempts (default: 3).",
    )
    parser.add_argument(
        "--pages",
        "-p",
        default=1,
        type=int,
        metavar="N",
        help="Follow 'next page' links up to N pages (default: 1).",
    )
    parser.add_argument(
        "--output",
        "-o",
        default=None,
        metavar="FILE",
        help="Optional output JSON file path.",
    )
    parser.add_argument(
        "--no-list",
        action="store_true",
        help="Set if the result is not expected to be a list.",
    )
    parser.add_argument(
        "--browser",
        default="chromium",
        choices=["chromium", "camoufox"],
        help="Browser to use. camoufox is a stealth Firefox for sites that block Chromium "
             "(needs: pip install -r requirements-camoufox.txt).",
    )
    parser.add_argument(
        "--format",
        dest="page_format",
        default="text",
        choices=["text", "markdown"],
        help="How page text is given to the model (default: text).",
    )
    parser.add_argument(
        "--mode",
        dest="read_mode",
        default=None,
        choices=["model", "hybrid", "selectors"],
        help="Who reads each page. model (default): the model reads every page. hybrid: the model reads "
             "page 1, learns selectors from its answer and reads the rest with them. selectors: only "
             "selectors saved by an earlier hybrid run, with no model call (no API key needed).",
    )
    parser.add_argument(
        "--learn",
        dest="learn_selectors",
        action="store_true",
        help="Same as --mode hybrid.",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Ask the model again even if the same text and fields were read before.",
    )
    parser.add_argument(
        "--ignore-robots",
        action="store_true",
        help="Don't check robots.txt. Only for sites you have permission to scrape.",
    )
    parser.add_argument(
        "--allow-bad-certs",
        action="store_true",
        help="Read a site even when its security certificate is expired or can't be trusted. "
             "It may not be the real site; only for sites you know.",
    )
    parser.add_argument(
        "--fast-pages",
        action="store_true",
        help="Read pages after the first without the browser, when the site sends the same content that way "
             "(needs: pip install curl_cffi).",
    )
    parser.add_argument(
        "--log-level",
        default="WARNING",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity (default: WARNING).",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s | %(name)s | %(levelname)s | %(message)s",
    )

    asyncio.run(
        run_scrape(
            url=args.url,
            schema=args.schema,
            max_retries=args.retries,
            output_file=args.output,
            expect_list=not args.no_list,
            max_pages=args.pages,
            use_cache=not args.no_cache,
            respect_robots=not args.ignore_robots,
            browser=args.browser,
            page_format=args.page_format,
            learn_selectors=args.learn_selectors,
            read_mode=args.read_mode,
            allow_bad_certs=args.allow_bad_certs,
            fast_pages=args.fast_pages,
        )
    )


if __name__ == "__main__":
    main()
