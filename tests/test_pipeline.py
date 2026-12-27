import json
import asyncio
import re

import pytest

from scraper import pipeline as pipeline_module
from scraper.brain import InputTooLargeError
from scraper.pipeline import ScraperPipeline


PAGE = "<main><p>Item one</p><p>Item two</p></main>"


class FakeNavigator:
    def __init__(self, **_):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def fetch(self, url, **_):
        return PAGE


class FakeBrain:
    """Replies with each queued response in turn."""

    def __init__(self, replies):
        self.replies = list(replies)

    async def extract(self, **_):
        return self.replies.pop(0)


@pytest.fixture(autouse=True)
def fake_navigator(monkeypatch):
    monkeypatch.setattr(pipeline_module, "Navigator", FakeNavigator)


def run(replies, max_retries=3):
    p = ScraperPipeline(max_retries=max_retries, api_key="test-key")
    p._brain = FakeBrain(replies)
    events = []
    result = asyncio.run(p.run("https://example.com", "name (string)", on_event=events.append))
    return result, events, p


def test_emits_each_step_in_order():
    result, events, p = run(['[{"name": "Item one"}]'])

    assert events == [
        {"type": "step", "step": "fetch", "page": 1, "max_pages": 1, "url": "https://example.com"},
        {"type": "step", "step": "distill", "html_chars": len(PAGE)},
        {"type": "step", "step": "infer", "text_chars": len("Item one\nItem two"), "attempt": 1, "max_attempts": 3},
        {"type": "step", "step": "validate", "attempt": 1, "max_attempts": 3},
        {"type": "page_done", "page": 1, "items": 1, "total_items": 1, "records": [{"name": "Item one"}]},
        {"type": "step", "step": "done"},
    ]
    assert result["items_count"] == 1
    assert p.step == "done"


def test_a_reply_of_records_with_nothing_in_them_is_asked_again():
    result, events, _ = run(['[{"name": null}, {"name": ""}]', '[{"name": "Item one"}]'])

    assert result["data"] == [{"name": "Item one"}]
    retries = [e for e in events if e["type"] == "retry"]
    assert len(retries) == 1 and "empty" in retries[0]["error"].lower()


def test_an_empty_list_is_not_asked_again_and_the_message_is_honest():
    brain_calls = []
    p = ScraperPipeline(max_retries=3, api_key="test-key")
    p._brain = FakeBrain(["[]", "[]", "[]"])
    original = p._brain.extract

    async def counting(**kw):
        brain_calls.append(1)
        return await original(**kw)

    p._brain.extract = counting

    with pytest.raises(RuntimeError) as info:
        asyncio.run(p.run("https://example.com", "name (string)"))

    assert len(brain_calls) == 1
    message = str(info.value)
    assert "found nothing that matches your request" in message
    assert "category, tag or search page" in message
    assert "JavaScript" not in message and "human check" not in message


def test_an_empty_list_on_a_page_that_mentions_a_check_says_so(monkeypatch):
    page = "<main>" + "<p>Real text here.</p>" * 120 + "<p>Select all images with buses</p></main>"

    async def fetch(self, url, **_):
        return page

    monkeypatch.setattr(FakeNavigator, "fetch", fetch)
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain(["[]"])

    with pytest.raises(RuntimeError, match="human check"):
        asyncio.run(p.run("https://example.com", "name (string)"))


def test_a_human_check_page_stops_before_the_model(monkeypatch):
    async def fetch(self, url, **_):
        return "<main><h1>Verify you are human</h1><p>Select all images with motorcycles</p></main>"

    monkeypatch.setattr(FakeNavigator, "fetch", fetch)
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain([])  # a model call would raise IndexError

    with pytest.raises(RuntimeError, match="human check .* can't pass"):
        asyncio.run(p.run("https://example.com", "name (string)"))


def test_emits_retry_with_reason_then_succeeds():
    result, events, _ = run(["not json", '[{"name": "Item one"}]'])

    retries = [e for e in events if e["type"] == "retry"]
    assert len(retries) == 1
    assert retries[0]["attempt"] == 1
    assert "Invalid JSON" in retries[0]["error"]
    assert [e["attempt"] for e in events if e.get("step") == "infer"] == [1, 2]
    assert result["items_count"] == 1


def test_emits_warning_when_output_was_cut_off():
    result, events, _ = run(['[{"name": "Item one"}, {"name": "Ite'])

    warnings = [e["message"] for e in events if e["type"] == "warning"]
    assert len(warnings) == 1
    assert warnings == result["warnings"]


def test_warns_when_model_reports_length_limit_even_if_json_parses():
    # The reply ended right after a closing bracket, so nothing needed repair,
    # but finish_reason said the output hit the token limit.
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain(['[{"name": "Item one"}]'])
    p._brain.truncated = True
    result = asyncio.run(p.run("https://example.com", "name (string)"))

    assert len(result["warnings"]) == 1
    assert "length limit after 1 complete items" in result["warnings"][0]


def test_step_shows_where_it_failed_after_retries_run_out():
    p = ScraperPipeline(max_retries=2, api_key="test-key")
    p._brain = FakeBrain(["nope", "still nope"])

    with pytest.raises(RuntimeError, match="after 2 attempts"):
        asyncio.run(p.run("https://example.com", "name (string)"))
    assert p.step == "validate"


def test_runs_without_a_callback():
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain(['[{"name": "Item one"}]'])

    assert asyncio.run(p.run("https://example.com", "name (string)"))["items_count"] == 1


def test_field_mismatch_is_retried_with_the_problems():
    result, events, _ = run(['[{"title": "wrong key"}]', '[{"name": "Item one"}]'])

    retries = [e for e in events if e["type"] == "retry"]
    assert len(retries) == 1
    assert 'missing "name"' in retries[0]["error"]
    assert result["data"] == [{"name": "Item one"}]
    assert result["warnings"] == []


def test_field_mismatch_on_last_attempt_keeps_data_with_warning():
    result, events, _ = run(['[{"name": 5, "x": 1}, {"x": 2}]'], max_retries=1)

    assert result["data"] == [{"name": "5", "x": 1}, {"x": 2}]
    assert len(result["warnings"]) == 1
    assert 'item 2: missing "name"' in result["warnings"][0]
    assert [e["message"] for e in events if e["type"] == "warning"] == result["warnings"]


# ── Multiple pages ──────────────────────────────────────────────────────────
class PagedNavigator(FakeNavigator):
    """Serves a small paginated site; "/boom" raises like a failed page load."""

    pages = {}

    async def fetch(self, url, **_):
        if url.endswith("/boom"):
            raise RuntimeError("net::ERR_CONNECTION_RESET")
        return self.pages[url]


def page_html(name, next_href=None):
    nav = f'<li class="next"><a href="{next_href}">next</a></li>' if next_href else ""
    return f"<main><p>{name}</p><ul>{nav}</ul></main>"


def run_pages(monkeypatch, pages, replies, max_pages, expect_list=True):
    PagedNavigator.pages = pages
    monkeypatch.setattr(pipeline_module, "Navigator", PagedNavigator)
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain(replies)
    events = []
    result = asyncio.run(
        p.run("https://site.test/1", "name (string)", expect_list=expect_list,
              on_event=events.append, max_pages=max_pages)
    )
    return result, events


SITE = {
    "https://site.test/1": page_html("one", "/2"),
    "https://site.test/2": page_html("two", "3"),
    "https://site.test/3": page_html("three"),
}


def test_follows_next_links_and_combines_items(monkeypatch):
    result, events = run_pages(
        monkeypatch, SITE, ['[{"name": "one"}]', '[{"name": "two"}]', '[{"name": "three"}]'], max_pages=5
    )

    assert result["data"] == [{"name": "one"}, {"name": "two"}, {"name": "three"}]
    assert result["items_count"] == 3
    assert result["pages_scraped"] == 3  # stopped early: page 3 has no next link
    fetches = [(e["page"], e["url"]) for e in events if e.get("step") == "fetch"]
    assert fetches == [(1, "https://site.test/1"), (2, "https://site.test/2"), (3, "https://site.test/3")]
    pages = [(e["page"], e["items"], e["total_items"]) for e in events if e["type"] == "page_done"]
    assert pages == [(1, 1, 1), (2, 1, 2), (3, 1, 3)]


def test_a_bad_certificate_that_was_allowed_is_reported_once(monkeypatch):
    seen = {}

    class Untrusted(PagedNavigator):
        def __init__(self, **kw):
            seen.update(kw)
            self.bad_certificates = {}

        async def fetch(self, url, **_):
            self.bad_certificates["site.test"] = "The security certificate of site.test has expired or isn't valid yet"
            return await super().fetch(url)

    PagedNavigator.pages = SITE
    monkeypatch.setattr(pipeline_module, "Navigator", Untrusted)
    p = ScraperPipeline(api_key="test-key", allow_bad_certs=True)
    p._brain = FakeBrain(['[{"name": "one"}]', '[{"name": "two"}]'])
    result = asyncio.run(p.run("https://site.test/1", "name (string)", max_pages=2))

    assert seen["allow_bad_certs"] is True
    assert result["items_count"] == 2
    assert len(result["warnings"]) == 1 and "opened anyway" in result["warnings"][0]


def test_each_finished_page_carries_its_own_records(monkeypatch):
    result, events = run_pages(
        monkeypatch, SITE, ['[{"name": "one"}]', '[{"name": "two"}]', '[{"name": "three"}]'], max_pages=5
    )

    pages = [e["records"] for e in events if e["type"] == "page_done"]
    assert pages == [[{"name": "one"}], [{"name": "two"}], [{"name": "three"}]]
    assert [record for page in pages for record in page] == result["data"]


def test_a_page_that_fails_sends_no_records(monkeypatch):
    site = {"https://site.test/1": page_html("one", "/boom")}
    result, events = run_pages(monkeypatch, site, ['[{"name": "one"}]'], max_pages=3)

    assert [e["records"] for e in events if e["type"] == "page_done"] == [[{"name": "one"}]]
    assert result["data"] == [{"name": "one"}]


def test_a_single_record_is_only_in_the_result(monkeypatch):
    _, events = run_pages(monkeypatch, SITE, ['{"name": "one"}'], max_pages=5, expect_list=False)

    assert ["records" in e for e in events if e["type"] == "page_done"] == [False]


def test_stops_at_max_pages(monkeypatch):
    result, _ = run_pages(monkeypatch, SITE, ['[{"name": "one"}]', '[{"name": "two"}]'], max_pages=2)

    assert result["pages_scraped"] == 2
    assert result["data"] == [{"name": "one"}, {"name": "two"}]


def test_does_not_loop_on_a_next_link_back_to_a_visited_page(monkeypatch):
    site = {"https://site.test/1": page_html("one", "/2"), "https://site.test/2": page_html("two", "/1")}
    result, _ = run_pages(monkeypatch, site, ['[{"name": "one"}]', '[{"name": "two"}]'], max_pages=10)

    assert result["pages_scraped"] == 2


def test_a_next_link_to_a_numbered_copy_of_the_page_is_skipped(monkeypatch):
    # Scrape This Site's first page links "next" to ?page_num=1, which shows the same rows.
    site = {
        "https://site.test/1": page_html("one", "/1?p=1"),
        "https://site.test/1?p=1": page_html("one", "/1?p=2"),
        "https://site.test/1?p=2": page_html("two"),
    }
    result, events = run_pages(monkeypatch, site, ['[{"name": "one"}]', '[{"name": "two"}]'], max_pages=3)

    assert result["data"] == [{"name": "one"}, {"name": "two"}]  # read once each, no duplicates
    assert result["pages_scraped"] == 2
    assert result["warnings"] == []
    assert [e["page"] for e in events if e["type"] == "page_done"] == [1, 2]
    skipped = [e for e in events if e["type"] == "page_skipped"]
    assert [e["url"] for e in skipped] == ["https://site.test/1?p=1"]


def test_a_skipped_copy_does_not_use_up_max_pages(monkeypatch):
    site = {
        "https://site.test/1": page_html("one", "/1?p=1"),
        "https://site.test/1?p=1": page_html("one", "/1?p=2"),
        "https://site.test/1?p=2": page_html("two", "/1?p=3"),
        "https://site.test/1?p=3": page_html("three"),
    }
    result, _ = run_pages(monkeypatch, site, ['[{"name": "one"}]', '[{"name": "two"}]'], max_pages=2)

    assert result["data"] == [{"name": "one"}, {"name": "two"}]
    assert result["pages_scraped"] == 2


def test_a_chain_of_copies_stops_after_the_allowed_repeats(monkeypatch):
    site = {"https://site.test/1": page_html("one", "/c1")}
    for n in range(1, pipeline_module.MAX_REPEATED_PAGES + 3):
        site[f"https://site.test/c{n}"] = page_html("one", f"/c{n + 1}")
    result, events = run_pages(monkeypatch, site, ['[{"name": "one"}]'], max_pages=20)

    assert result["data"] == [{"name": "one"}]
    assert result["pages_scraped"] == 1
    fetched = [e["url"] for e in events if e.get("step") == "fetch"]
    assert len(fetched) == 1 + pipeline_module.MAX_REPEATED_PAGES + 1


def test_later_page_failure_keeps_earlier_items(monkeypatch):
    site = {"https://site.test/1": page_html("one", "/boom")}
    result, _ = run_pages(monkeypatch, site, ['[{"name": "one"}]'], max_pages=3)

    assert result["data"] == [{"name": "one"}]
    assert result["pages_scraped"] == 1
    assert result["warnings"] == [
        "Stopped after page 1: page 2 (https://site.test/boom) failed: net::ERR_CONNECTION_RESET"
    ]


def test_first_page_failure_still_raises(monkeypatch):
    site = {"https://site.test/1": page_html("one")}
    with pytest.raises(RuntimeError, match="after 3 attempts"):
        run_pages(monkeypatch, site, ["bad", "bad", "bad"], max_pages=3)


def test_page_warnings_say_which_page(monkeypatch):
    result, _ = run_pages(
        monkeypatch, SITE, ['[{"name": "one"}]', '[{"name": "two"}, {"name": "tr'], max_pages=2
    )

    assert len(result["warnings"]) == 1
    assert result["warnings"][0].startswith("Page 2: The model's output hit its length limit")


def test_single_object_reads_only_the_first_page(monkeypatch):
    result, _ = run_pages(monkeypatch, SITE, ['{"name": "one"}'], max_pages=5, expect_list=False)

    assert result["data"] == {"name": "one"}
    assert result["pages_scraped"] == 1


def test_warns_when_a_fallback_model_answered():
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain(['[{"name": "Item one"}]'])
    p._brain.preferred_model = "openai/gpt-oss-120b"
    p._brain.model_used = "openai/gpt-oss-20b"
    result = asyncio.run(p.run("https://example.com", "name (string)"))

    assert len(result["warnings"]) == 1
    assert "a backup model answered instead" in result["warnings"][0]
    assert "gpt-oss" not in result["warnings"][0]


def test_no_fallback_warning_when_preferred_model_answered():
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain(['[{"name": "Item one"}]'])
    p._brain.preferred_model = p._brain.model_used = "openai/gpt-oss-120b"
    result = asyncio.run(p.run("https://example.com", "name (string)"))

    assert result["warnings"] == []


LONG_PAGE = "<main>" + "".join(f"<p>Item {i:02d} " + "y" * 990 + "</p>" for i in range(30)) + "</main>"


class RecordingBrain(FakeBrain):
    def __init__(self, replies):
        super().__init__(replies)
        self.calls = []

    async def extract(self, **kwargs):
        self.calls.append(kwargs)
        return self.replies.pop(0)


def run_long(monkeypatch, replies, expect_list=True):
    async def fetch(self, url, **_):
        return LONG_PAGE

    monkeypatch.setattr(FakeNavigator, "fetch", fetch)
    p = ScraperPipeline(api_key="test-key")
    p._brain = RecordingBrain(replies)
    events = []
    result = asyncio.run(
        p.run("https://example.com", "name (string)", expect_list=expect_list, on_event=events.append)
    )
    return result, events, p._brain.calls


class SizeLimitedBrain:
    """Refuses text over *limit* characters as too long; otherwise names the items it contains."""

    def __init__(self, limit):
        self.limit = limit
        self.sizes = []

    async def extract(self, cleaned_text, **_):
        self.sizes.append(len(cleaned_text))
        if len(cleaned_text) > self.limit:
            raise InputTooLargeError("too long")
        names = re.findall(r"Item \d\d", cleaned_text)
        return json.dumps([{"name": n} for n in dict.fromkeys(names)])


def run_sized(monkeypatch, limit, expect_list=True):
    async def fetch(self, url, **_):
        return LONG_PAGE

    monkeypatch.setattr(FakeNavigator, "fetch", fetch)
    p = ScraperPipeline(api_key="test-key")
    p._brain = SizeLimitedBrain(limit)
    result = asyncio.run(p.run("https://example.com", "name (string)", expect_list=expect_list))
    return result, p._brain.sizes


def test_part_too_long_for_one_request_is_split_and_merged(monkeypatch):
    result, sizes = run_sized(monkeypatch, limit=8_000)

    assert [r["name"] for r in result["data"]] == [f"Item {i:02d}" for i in range(30)]
    assert result["warnings"] == []
    assert any(size > 8_000 for size in sizes) and any(size <= 8_000 for size in sizes)


def test_split_stops_after_the_allowed_number_of_halvings(monkeypatch):
    with pytest.raises(InputTooLargeError):
        run_sized(monkeypatch, limit=200)


def test_single_record_too_long_is_not_split(monkeypatch):
    with pytest.raises(InputTooLargeError):
        run_sized(monkeypatch, limit=2_000, expect_list=False)


def test_long_page_is_read_in_parts_and_merged(monkeypatch):
    result, events, calls = run_long(
        monkeypatch,
        [
            '[{"name": "Item 00"}, {"name": "Item 01"}]',
            '[{"name": "Item 01"}, {"name": "Item 02"}]',  # Item 01 again, from the overlap
            '[{"name": "Item 03"}]',
        ],
    )

    assert [c["part"] for c in calls] == [(1, 3), (2, 3), (3, 3)]
    assert all(len(c["cleaned_text"]) <= 15_000 for c in calls)
    assert result["data"] == [{"name": f"Item 0{i}"} for i in range(4)]
    assert result["warnings"] == []
    infer = [e for e in events if e.get("step") == "infer"]
    assert [(e["part"], e["parts"]) for e in infer] == [(1, 3), (2, 3), (3, 3)]
    assert [e["total_items"] for e in events if e["type"] == "part_done"] == [2, 3, 4]


def test_part_without_items_is_fine_and_ends_the_list(monkeypatch):
    result, events, calls = run_long(monkeypatch, ['[{"name": "Item 00"}]', "[]"])

    assert len(calls) == 2  # part 3 skipped: the list ended in part 2
    assert result["data"] == [{"name": "Item 00"}]
    assert [e["stopped"] for e in events if e["type"] == "part_done"] == [False, True]


def test_items_after_an_empty_first_part_are_found(monkeypatch):
    result, _, calls = run_long(monkeypatch, ["[]", '[{"name": "Item 12"}]', "[]"])

    assert len(calls) == 3
    assert result["data"] == [{"name": "Item 12"}]


def test_no_items_in_any_part_is_an_error(monkeypatch):
    with pytest.raises(RuntimeError, match="No items matching your fields"):
        run_long(monkeypatch, ["[]", "[]", "[]"])


def test_part_warnings_say_which_part(monkeypatch):
    result, _, _ = run_long(
        monkeypatch, ['[{"name": "Item 00"}]', '[{"name": "Item 10"}, {"name": "It', '[{"name": "Item 20"}]']
    )

    assert len(result["warnings"]) == 1
    assert result["warnings"][0].startswith("Part 2 of 3: The model's output hit its length limit")


def test_single_record_reads_only_the_first_part(monkeypatch):
    result, _, calls = run_long(monkeypatch, ['{"name": "Item 00"}'], expect_list=False)

    assert len(calls) == 1
    assert "part" not in calls[0]
    assert len(calls[0]["cleaned_text"]) == 12_000
    assert result["warnings"][0].startswith("Only the first 12,000")


def test_streams_a_screenshot_event_when_asked(monkeypatch):
    calls = []

    async def fetch(self, url, **kwargs):
        calls.append(kwargs)
        self.last_screenshot = {"jpeg": b"\xff\xd8jpeg", "width": 1920, "height": 1200}
        return PAGE

    monkeypatch.setattr(FakeNavigator, "fetch", fetch)
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain(['[{"name": "Item one"}]'])
    events = []
    result = asyncio.run(p.run("https://example.com", "name (string)", on_event=events.append, screenshots=True))

    shots = [e for e in events if e["type"] == "screenshot"]
    assert calls[0]["screenshot"] is True
    assert len(shots) == 1
    assert shots[0]["page"] == 1 and shots[0]["width"] == 1920 and shots[0]["height"] == 1200
    assert shots[0]["image"].startswith("data:image/jpeg;base64,")
    assert "image" not in str(result)


def test_no_screenshot_by_default(monkeypatch):
    calls = []

    async def fetch(self, url, **kwargs):
        calls.append(kwargs)
        return PAGE

    monkeypatch.setattr(FakeNavigator, "fetch", fetch)
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain(['[{"name": "Item one"}]'])
    events = []
    asyncio.run(p.run("https://example.com", "name (string)", on_event=events.append))

    assert calls[0]["screenshot"] is False
    assert not [e for e in events if e["type"] == "screenshot"]


def names(prefix, n):
    return json.dumps([{"name": f"{prefix}{i}"} for i in range(n)])


TWO_PAGES = {"https://site.test/1": page_html("one", "/2"), "https://site.test/2": page_html("two")}


def test_short_later_page_is_read_again_and_larger_result_kept(monkeypatch):
    result, _ = run_pages(monkeypatch, TWO_PAGES, [names("a", 20), names("b", 3), names("c", 18)], max_pages=2)

    assert result["items_count"] == 38
    assert result["data"][20:] == [{"name": f"c{i}"} for i in range(18)]
    assert result["warnings"] == []


def test_page_still_short_after_second_read_gets_a_note(monkeypatch):
    result, _ = run_pages(monkeypatch, TWO_PAGES, [names("a", 20), names("b", 3), names("c", 2)], max_pages=2)

    assert result["items_count"] == 23  # the first read (3) beats the second (2)
    assert len(result["warnings"]) == 1
    assert result["warnings"][0].startswith("Page 2: Only 3 records here, while earlier pages had 20")


def test_small_pages_are_not_reread(monkeypatch):
    # Earlier pages under SHORT_PAGE_MIN records: a short page is normal, no extra call.
    result, _ = run_pages(monkeypatch, TWO_PAGES, [names("a", 6), names("b", 1)], max_pages=2)

    assert result["items_count"] == 7
    assert result["warnings"] == []


def test_emits_highlight_boxes_for_located_records(monkeypatch):
    from tests.test_locate import BOOKS, card_page

    async def fetch(self, url, **kwargs):
        self.last_screenshot = {"jpeg": b"jpg", "width": 1000, "height": 1600, "layout": card_page(BOOKS)}
        return PAGE

    monkeypatch.setattr(FakeNavigator, "fetch", fetch)
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain(['[{"title": "Tipping the Velvet", "price": 53.74}, {"title": "Missing", "price": 1.0}]'])
    events = []
    asyncio.run(p.run("https://example.com", "title (string), price (float)", on_event=events.append, screenshots=True))

    marks = [e for e in events if e["type"] == "highlights"]
    assert len(marks) == 1
    assert marks[0]["page"] == 1
    assert marks[0]["boxes"] == [{"i": 0, "x": 100, "y": 400, "w": 200, "h": 300}]


JOB_PAGE = "<main>" + "".join(
    f"<div><h3>{t}</h3><p>{c}</p><p>{y}</p><p>Bengaluru</p><p>Build and ship models for clients.</p></div>"
    for t, c, y in [("Associate AI/ML Engineer", "Optum", "3-8 Yrs"), ("HCL Weekend Drive", "HCLTech", "6-11 Yrs")]
    + [("AI / ML Engineer", "Accenture", f"{n}-{n + 3} Yrs") for n in range(2, 8)]
) + "<p>About us</p></main>"


def job(t, c, y):
    return {"title": t, "company": c, "experience": y, "location": "Bengaluru"}


def run_jobs(monkeypatch, replies):
    async def fetch(self, url, **_):
        return JOB_PAGE

    monkeypatch.setattr(FakeNavigator, "fetch", fetch)
    p = ScraperPipeline(api_key="test-key")
    p._brain = RecordingBrain(replies)
    result = asyncio.run(p.run("https://example.com", "title, company, experience, location"))
    return result, p._brain.calls


def test_items_after_where_the_model_stopped_are_read(monkeypatch):
    first = [job("Associate AI/ML Engineer", "Optum", "3-8 Yrs"), job("HCL Weekend Drive", "HCLTech", "6-11 Yrs"),
             job("AI / ML Engineer", "Accenture", "2-5 Yrs")]
    rest = [job("AI / ML Engineer", "Accenture", f"{n}-{n + 3} Yrs") for n in range(2, 8)]
    result, calls = run_jobs(monkeypatch, [json.dumps(first), json.dumps(rest)])

    assert len(calls) == 2
    assert calls[1]["cleaned_text"].startswith("AI / ML Engineer")
    assert result["items_count"] == 8  # the repeated 2-5 Yrs job is merged


def test_complete_page_is_read_once(monkeypatch):
    jobs = [job("Associate AI/ML Engineer", "Optum", "3-8 Yrs"), job("HCL Weekend Drive", "HCLTech", "6-11 Yrs")]
    jobs += [job("AI / ML Engineer", "Accenture", f"{n}-{n + 3} Yrs") for n in range(2, 8)]
    result, calls = run_jobs(monkeypatch, [json.dumps(jobs)])

    assert len(calls) == 1 and result["items_count"] == 8


def test_load_more_presses_are_passed_on_and_reported(monkeypatch):
    seen = {}

    async def fetch(self, url, load_more=0, **_):
        seen["load_more"] = load_more
        self.load_more_presses = 2
        return PAGE

    monkeypatch.setattr(FakeNavigator, "fetch", fetch)
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain(['[{"name": "Item one"}]'])
    events = []
    asyncio.run(p.run("https://example.com", "name (string)", load_more=4, on_event=events.append))

    assert seen["load_more"] == 4
    assert {"type": "loaded_more", "page": 1, "presses": 2} in events


# ── robots.txt and the extraction cache ──────────────────────────────────────

from scraper.robots import RobotsDisallowed  # noqa: E402


class Blocking:
    def __init__(self, blocked_after=0):
        self.calls = 0
        self.blocked_after = blocked_after

    async def check(self, url):
        self.calls += 1
        if self.calls > self.blocked_after:
            raise RobotsDisallowed("robots.txt on example.com asks bots not to read /. Markpull stopped.")


def test_robots_block_on_the_first_page_stops_the_run_before_any_fetch():
    p = ScraperPipeline(api_key="test-key")
    p._robots = Blocking()
    p._brain = FakeBrain([])
    events = []

    with pytest.raises(RobotsDisallowed, match="Markpull stopped"):
        asyncio.run(p.run("https://example.com", "name (string)", on_event=events.append))
    assert not [e for e in events if e.get("step") == "fetch"]


def test_robots_block_on_a_later_page_keeps_earlier_results_and_warns(monkeypatch):
    pages = {
        "https://example.com/1": '<main><a rel="next" href="/2">Next</a><p>Item one</p></main>',
        "https://example.com/2": "<main><p>Item two</p></main>",
    }

    class Pages(FakeNavigator):
        async def fetch(self, url, **_):
            return pages[url]

    monkeypatch.setattr(pipeline_module, "Navigator", Pages)
    p = ScraperPipeline(api_key="test-key")
    p._robots = Blocking(blocked_after=1)
    p._brain = FakeBrain(['[{"name": "Item one"}]'])

    result = asyncio.run(p.run("https://example.com/1", "name (string)", max_pages=2))

    assert result["items_count"] == 1
    assert any("Stopped after page 1" in w and "Markpull stopped" in w for w in result["warnings"])


def test_robots_check_can_be_turned_off():
    p = ScraperPipeline(api_key="test-key", respect_robots=False)

    assert p._robots is None


def test_a_robots_warning_is_reported():
    class Unreadable:
        async def check(self, url):
            return "Couldn't read robots.txt on example.com, so it wasn't checked."

    p = ScraperPipeline(api_key="test-key")
    p._robots = Unreadable()
    p._brain = FakeBrain(['[{"name": "Item one"}]'])

    result = asyncio.run(p.run("https://example.com", "name (string)"))

    assert result["warnings"] == ["Couldn't read robots.txt on example.com, so it wasn't checked."]


def test_same_text_and_fields_reuse_the_answer_instead_of_asking_again():
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain(['[{"name": "Item one"}]'])
    events = []
    first = asyncio.run(p.run("https://example.com", "name (string)"))
    # No replies are left: a second model call would raise IndexError.
    second = asyncio.run(p.run("https://example.com", "name (string)", on_event=events.append))

    assert second["data"] == first["data"] == [{"name": "Item one"}]
    assert any(e["type"] == "cache_hit" for e in events)


def test_a_different_schema_asks_again():
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain(['[{"name": "Item one"}]', '[{"title": "Item one"}]'])

    asyncio.run(p.run("https://example.com", "name (string)"))
    second = asyncio.run(p.run("https://example.com", "title (string)"))

    assert second["data"] == [{"title": "Item one"}]


def test_a_reply_that_came_with_a_warning_is_not_cached():
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain(['[{"name": "Item one"}, {"name": "Ite'])
    first = asyncio.run(p.run("https://example.com", "name (string)"))
    assert first["warnings"]

    p._brain = FakeBrain(['[{"name": "Item one"}, {"name": "Item two"}]'])
    second = asyncio.run(p.run("https://example.com", "name (string)"))

    assert second["items_count"] == 2 and not second["warnings"]


def test_cache_can_be_turned_off():
    p = ScraperPipeline(api_key="test-key", use_cache=False)
    p._brain = FakeBrain(['[{"name": "Item one"}]', '[{"name": "Item one"}]'])

    asyncio.run(p.run("https://example.com", "name (string)"))
    asyncio.run(p.run("https://example.com", "name (string)"))

    assert p._cache is None and p._brain.replies == []


def test_a_broken_cache_does_not_break_the_run():
    class Broken:
        def get(self, key):
            raise OSError("disk full")

        def set(self, key, value):
            raise OSError("disk full")

    p = ScraperPipeline(api_key="test-key")
    p._cache = Broken()
    p._brain = FakeBrain(['[{"name": "Item one"}]'])

    assert asyncio.run(p.run("https://example.com", "name (string)"))["items_count"] == 1


def test_a_page_read_again_for_being_short_does_not_get_the_cached_answer_back(monkeypatch):
    # Run 1 caches a 3-item read of page 2 (both reads found 3). In run 2 the
    # first read of page 2 is the cached 3; the re-read must still ask the model.
    run_pages(monkeypatch, TWO_PAGES, [names("a", 20), names("b", 3), names("b", 3)], max_pages=2)
    result, _ = run_pages(monkeypatch, TWO_PAGES, [names("c", 18)], max_pages=2)

    assert result["items_count"] == 38


def test_the_chosen_browser_reaches_the_navigator(monkeypatch):
    seen = {}

    class Recording(FakeNavigator):
        def __init__(self, **kw):
            seen.update(kw)

    monkeypatch.setattr(pipeline_module, "Navigator", Recording)
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain(['[{"name": "Item one"}]'])

    asyncio.run(p.run("https://example.com", "name (string)", browser="camoufox"))

    assert seen == {"headless": True, "browser": "camoufox", "allow_bad_certs": False}


def test_markdown_page_format_reaches_the_model_as_markdown(monkeypatch):
    class Page(FakeNavigator):
        async def fetch(self, url, **_):
            return "<main><h1>Books</h1><ul><li>One</li><li>Two</li></ul></main>"

    seen = []

    class Recording(FakeBrain):
        async def extract(self, **kw):
            seen.append(kw["cleaned_text"])
            return '[{"name": "One"}]'

    monkeypatch.setattr(pipeline_module, "Navigator", Page)
    p = ScraperPipeline(api_key="test-key", page_format="markdown")
    p._brain = Recording([])

    asyncio.run(p.run("https://example.com", "name (string)"))

    assert seen == ["# Books\n- One\n- Two"]


def test_unknown_page_format_is_rejected():
    with pytest.raises(ValueError, match="Unknown page_format 'xml'"):
        ScraperPipeline(api_key="test-key", page_format="xml")


# ── learned selectors ────────────────────────────────────────────────────────

FIELDS = "name (string), n (integer)"


def jobs_page(names, next_href=None, cls="job"):
    cards = "".join(f'<article class="{cls}"><h2>{name}</h2><span class="n">{i + 1}</span></article>'
                    for i, name in enumerate(names))
    nav = f'<li class="next"><a href="{next_href}">next</a></li>' if next_href else ""
    return f"<main>{cards}<ul>{nav}</ul></main>"


def records(names):
    return [{"name": name, "n": i + 1} for i, name in enumerate(names)]


def run_learning(monkeypatch, pages, replies, max_pages=3, learn=True):
    PagedNavigator.pages = pages
    monkeypatch.setattr(pipeline_module, "Navigator", PagedNavigator)
    p = ScraperPipeline(api_key="test-key", learn_selectors=learn)
    p._brain = FakeBrain(replies)
    events = []
    result = asyncio.run(p.run("https://site.test/1", FIELDS, on_event=events.append, max_pages=max_pages))
    return result, events, p


A, B, C = ["Ann", "Bob", "Cy", "Di"], ["Eve", "Flo", "Gus", "Hal"], ["Ivy", "Jon", "Kai", "Lee"]
JOBS = {
    "https://site.test/1": jobs_page(A, "/2"),
    "https://site.test/2": jobs_page(B, "3"),
    "https://site.test/3": jobs_page(C),
}


def test_later_pages_are_read_without_the_model_once_selectors_are_learned(monkeypatch):
    brain_replies = [json.dumps(records(A))]  # a second model call would run out of replies and fail
    result, events, p = run_learning(monkeypatch, JOBS, brain_replies)

    assert result["data"] == records(A) + records(B) + records(C)
    assert result["selector_pages"] == [2, 3]
    assert [e["page"] for e in events if e["type"] == "selectors_used"] == [2, 3]
    assert result["warnings"] == []


def decimals_site():
    page = {n: jobs_page(names, nxt) for n, names, nxt in ((1, A, "/2"), (2, B, "3"), (3, C, None))}
    return {f"https://site.test/{n}": re.sub(r'class="n">(\d)<', r'class="n">\1.75<', html) for n, html in page.items()}


def with_decimals(names):
    return [{"name": r["name"], "n": r["n"] + 0.75} for r in records(names)]


def test_decimals_in_a_whole_number_field_are_kept_with_one_note(monkeypatch):
    replies = [json.dumps(with_decimals(x)) for x in (A, B, C)]
    result, events, _ = run_learning(monkeypatch, decimals_site(), replies, learn=False)

    assert result["data"] == with_decimals(A) + with_decimals(B) + with_decimals(C)
    assert result["warnings"] == ['"n" has decimals on the page, so the exact numbers were kept instead of whole ones.']
    assert not [e for e in events if e["type"] == "retry"]  # asking again makes the model cut them


def test_the_note_about_decimals_does_not_stop_learning(monkeypatch):
    result, _, _ = run_learning(monkeypatch, decimals_site(), [json.dumps(with_decimals(A))])

    assert result["selector_pages"] == [2, 3]
    assert result["data"] == with_decimals(A) + with_decimals(B) + with_decimals(C)
    assert len(result["warnings"]) == 1


def test_selectors_are_not_learned_unless_asked_for(monkeypatch):
    replies = [json.dumps(records(x)) for x in (A, B, C)]
    result, events, _ = run_learning(monkeypatch, JOBS, replies, learn=False)

    assert result["selector_pages"] == []
    assert result["items_count"] == 12


def test_a_page_that_does_not_fit_goes_back_to_the_model_and_selectors_are_relearned(monkeypatch):
    site = dict(JOBS)
    site["https://site.test/2"] = jobs_page(B, "3", cls="redesigned")
    site["https://site.test/3"] = jobs_page(C, cls="redesigned")  # the redesign continues
    replies = [json.dumps(records(A)), json.dumps(records(B))]  # page 3 must not need the model
    result, events, _ = run_learning(monkeypatch, site, replies)

    assert result["data"] == records(A) + records(B) + records(C)
    assert result["selector_pages"] == [3]  # relearned from the model's answer on page 2
    rejected = [e for e in events if e["type"] == "selectors_rejected"]
    assert [e["page"] for e in rejected] == [2]


INVENTED = json.dumps([{"name": f"made up {i}", "n": i} for i in range(4)])


def test_an_unusual_page_that_cannot_be_learned_from_does_not_cost_the_old_selectors(monkeypatch):
    site = dict(JOBS)
    site["https://site.test/2"] = jobs_page(B, "3", cls="redesigned")  # one odd page
    site["https://site.test/3"] = jobs_page(C)  # then the usual layout again
    result, events, _ = run_learning(monkeypatch, site, [json.dumps(records(A)), INVENTED])

    assert result["selector_pages"] == [3]
    assert [e["page"] for e in events if e["type"] == "selectors_rejected"] == [2]


def test_selectors_that_keep_failing_are_dropped(monkeypatch):
    site = {"https://site.test/1": jobs_page(A, "/2")}
    for n in (2, 3, 4):
        # Different people on each page: pages with the same text would be skipped as repeats.
        site[f"https://site.test/{n}"] = jobs_page([f"{name}{n}" for name in B], f"/{n + 1}", cls="redesigned")
    site["https://site.test/5"] = jobs_page(C)  # the old layout is back, but the old selectors are gone
    replies = [json.dumps(records(A)), INVENTED, INVENTED, INVENTED, json.dumps(records(C))]
    result, _, _ = run_learning(monkeypatch, site, replies, max_pages=5)

    assert result["selector_pages"] == []
    assert result["items_count"] == 20  # page 5 went to the model: the old selectors were gone


def test_a_layout_change_that_was_a_one_off_goes_back_to_the_earlier_selectors(monkeypatch):
    site = dict(JOBS)
    site["https://site.test/2"] = jobs_page(B, "3", cls="redesigned")  # relearned from the model's answer
    site["https://site.test/3"] = jobs_page(C)  # and back to the original layout
    result, events, _ = run_learning(monkeypatch, site, [json.dumps(records(A)), json.dumps(records(B))])

    assert result["selector_pages"] == [3]
    assert [e["page"] for e in events if e["type"] == "selectors_rolled_back"] == [3]
    assert result["data"] == records(A) + records(B) + records(C)


D = ["Max", "Ned", "Oz", "Pia"]


def decoy_page(names, next_href=None):
    """Same blocks and fields, but a decoy element now comes first with the class the selector uses."""
    cards = "".join(
        f'<article class="job"><h2>{name}</h2><span class="n">99</span><span class="n real">{i + 1}</span></article>'
        for i, name in enumerate(names)
    )
    nav = f'<li class="next"><a href="{next_href}">next</a></li>' if next_href else ""
    return f"<main>{cards}<ul>{nav}</ul></main>"


def test_every_so_often_the_model_checks_the_selectors_and_a_good_wrapper_stays(monkeypatch):
    monkeypatch.setattr(pipeline_module, "SPOT_CHECK_EVERY", 2)
    site = dict(JOBS)
    site["https://site.test/3"] = jobs_page(C, "/4")
    site["https://site.test/4"] = jobs_page(D)
    replies = [json.dumps(records(A)), json.dumps(records(C))]  # the model reads pages 1 and 3
    result, events, _ = run_learning(monkeypatch, site, replies, max_pages=4)

    assert result["selector_pages"] == [2, 4]
    assert result["data"] == records(A) + records(B) + records(C) + records(D)
    assert [e["page"] for e in events if e["type"] == "selectors_check"] == [3]
    checked = [e for e in events if e["type"] == "selectors_checked"]
    assert len(checked) == 1 and checked[0]["agreement"] == 1.0


def test_a_spot_check_catches_selectors_that_pass_every_test_but_read_the_wrong_thing(monkeypatch):
    monkeypatch.setattr(pipeline_module, "SPOT_CHECK_EVERY", 2)
    site = {
        "https://site.test/1": jobs_page(A, "/2"),
        "https://site.test/2": jobs_page(B, "/3"),
        "https://site.test/3": decoy_page(C, "/4"),
        "https://site.test/4": decoy_page(D),
    }
    replies = [json.dumps(records(A)), json.dumps(records(C))]
    result, events, _ = run_learning(monkeypatch, site, replies, max_pages=4)

    drift = [e for e in events if e["type"] == "selectors_drift"]
    assert [e["page"] for e in drift] == [3] and drift[0]["agreement"] < 0.9
    assert result["data"] == records(A) + records(B) + records(C) + records(D)  # no wrong value got through
    assert result["selector_pages"] == [2, 4]  # page 4 read by the selectors learned again from page 3


def test_nothing_is_learned_from_values_that_are_not_on_the_page(monkeypatch):
    invented = [{"name": f"made up {i}", "n": i} for i in range(4)]
    replies = [json.dumps(invented), json.dumps(records(B))]  # page 2 is clean and teaches page 3
    result, _, _ = run_learning(monkeypatch, JOBS, replies)

    assert result["items_count"] == 12
    assert 2 not in result["selector_pages"]  # page 1 taught nothing; page 2 (clean) did


def test_nothing_is_learned_from_an_answer_that_came_with_a_warning(monkeypatch):
    site = dict(JOBS)
    site["https://site.test/1"] = jobs_page(A, "/2").replace("<main>", "<main><p>" + "filler " * 100 + "</p>")
    replies = [json.dumps(records(A)), json.dumps(records(B))]
    PagedNavigator.pages = site
    monkeypatch.setattr(pipeline_module, "Navigator", PagedNavigator)
    p = ScraperPipeline(api_key="test-key", learn_selectors=True, max_chars=200)
    p._brain = FakeBrain(replies)
    result = asyncio.run(p.run("https://site.test/1", FIELDS, max_pages=3))

    assert any("cut off" in w for w in result["warnings"])  # page 1 was cut short
    assert result["selector_pages"] == [3]  # learned from page 2, not from the warned page 1


# ── read modes ───────────────────────────────────────────────────────────────


def run_mode(monkeypatch, mode, pages=JOBS, replies=(), max_pages=3, expect_list=True):
    PagedNavigator.pages = pages
    monkeypatch.setattr(pipeline_module, "Navigator", PagedNavigator)
    p = ScraperPipeline(api_key="test-key", read_mode=mode)
    p._brain = FakeBrain(replies) if mode != "selectors" else None
    events = []
    result = asyncio.run(p.run("https://site.test/1", FIELDS, expect_list=expect_list, on_event=events.append, max_pages=max_pages))
    return result, events


def learn_first(monkeypatch, pages=JOBS):
    """A hybrid run that saves selectors for the site."""
    return run_mode(monkeypatch, "hybrid", pages, [json.dumps(records(A))], max_pages=1)


def test_the_old_learn_selectors_flag_means_hybrid_and_modes_are_checked():
    assert ScraperPipeline(api_key="k", learn_selectors=True)._mode == "hybrid"
    assert ScraperPipeline(api_key="k")._mode == "model"
    assert ScraperPipeline(api_key="k", read_mode="hybrid", learn_selectors=False)._mode == "hybrid"
    with pytest.raises(ValueError, match="read_mode"):
        ScraperPipeline(api_key="k", read_mode="offline")


def test_saved_selectors_read_every_page_with_no_model_and_no_api_key(monkeypatch):
    learn_first(monkeypatch)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    PagedNavigator.pages = JOBS
    monkeypatch.setattr(pipeline_module, "Navigator", PagedNavigator)
    p = ScraperPipeline(read_mode="selectors")  # no api_key at all
    assert p._brain is None
    result = asyncio.run(p.run("https://site.test/1", FIELDS, max_pages=3))

    assert result["data"] == records(A) + records(B) + records(C)
    assert result["selector_pages"] == [1, 2, 3]
    assert result["read_mode"] == "selectors" and result["warnings"] == []


def test_selectors_only_never_asks_the_model_to_check_them(monkeypatch):
    learn_first(monkeypatch)
    monkeypatch.setattr(pipeline_module, "SPOT_CHECK_EVERY", 1)  # hybrid would check every page
    result, events = run_mode(monkeypatch, "selectors")

    assert result["selector_pages"] == [1, 2, 3]
    assert not [e for e in events if e["type"] == "selectors_check"]


def test_selectors_only_says_what_to_do_when_nothing_is_saved(monkeypatch):
    with pytest.raises(RuntimeError, match="no saved selectors.*Hybrid"):
        run_mode(monkeypatch, "selectors")


def test_selectors_only_does_not_use_selectors_saved_for_other_fields(monkeypatch):
    learn_first(monkeypatch)
    PagedNavigator.pages = JOBS
    monkeypatch.setattr(pipeline_module, "Navigator", PagedNavigator)
    p = ScraperPipeline(read_mode="selectors")
    with pytest.raises(RuntimeError, match="no saved selectors"):
        asyncio.run(p.run("https://site.test/1", "name (string)", max_pages=1))


def test_selectors_only_stops_on_a_first_page_that_does_not_fit(monkeypatch):
    learn_first(monkeypatch)
    site = {"https://site.test/1": jobs_page(A, cls="redesigned")}
    with pytest.raises(RuntimeError, match="don't fit this page.*Hybrid"):
        run_mode(monkeypatch, "selectors", site)


def test_selectors_only_keeps_earlier_pages_when_a_later_one_does_not_fit(monkeypatch):
    learn_first(monkeypatch)
    site = dict(JOBS)
    site["https://site.test/2"] = jobs_page(B, "3", cls="redesigned")
    result, _ = run_mode(monkeypatch, "selectors", site)

    assert result["data"] == records(A)
    assert result["selector_pages"] == [1]
    assert any("Stopped after page 1" in w and "don't fit" in w for w in result["warnings"])


def test_selectors_only_reads_lists_only(monkeypatch):
    with pytest.raises(ValueError, match="lists"):
        run_mode(monkeypatch, "selectors", expect_list=False)


def test_hybrid_mode_behaves_like_learn_selectors(monkeypatch):
    result, _ = run_mode(monkeypatch, "hybrid", JOBS, [json.dumps(records(A))])
    assert result["selector_pages"] == [2, 3] and result["read_mode"] == "hybrid"


def test_model_mode_never_reads_with_selectors(monkeypatch):
    run_mode(monkeypatch, "hybrid", JOBS, [json.dumps(records(A))])  # selectors are saved now
    replies = [json.dumps(records(x)) for x in (A, B, C)]
    result, _ = run_mode(monkeypatch, "model", JOBS, replies)

    assert result["selector_pages"] == [] and result["read_mode"] == "model"


def test_the_reason_selectors_were_not_saved_is_reported(monkeypatch):
    invented = json.dumps([{"name": f"made up {i}", "n": i} for i in range(4)])
    result, events = run_mode(monkeypatch, "hybrid", JOBS, [invented], max_pages=1)

    assert result["selector_pages"] == []
    assert "no repeated block" in result["selector_notice"]
    assert [e["reason"] for e in events if e["type"] == "selectors_not_saved"] == [result["selector_notice"]]


def test_a_yes_no_field_is_the_reason_given_when_selectors_cannot_be_saved(monkeypatch):
    PagedNavigator.pages = JOBS
    monkeypatch.setattr(pipeline_module, "Navigator", PagedNavigator)
    p = ScraperPipeline(api_key="k", read_mode="hybrid")
    p._brain = FakeBrain([json.dumps([dict(r, ok=True) for r in records(A)])])
    result = asyncio.run(p.run("https://site.test/1", FIELDS + ", ok (boolean)", max_pages=1))

    assert "yes/no" in result["selector_notice"]


def test_there_is_no_notice_when_selectors_were_saved_or_not_asked_for(monkeypatch):
    saved, _ = run_mode(monkeypatch, "hybrid", JOBS, [json.dumps(records(A))], max_pages=1)
    assert saved["selector_notice"] is None
    model, _ = run_mode(monkeypatch, "model", JOBS, [json.dumps(records(A))], max_pages=1)
    assert model["selector_notice"] is None


def test_a_field_the_selectors_leave_blank_is_reported_on_each_such_page(monkeypatch):
    answer = [{**r, list(r)[-1]: None} for r in records(A)]
    result, _ = run_mode(monkeypatch, "hybrid", JOBS, [json.dumps(answer)])
    name = list(records(A)[0])[-1]

    assert result["selector_pages"] == [2, 3]
    assert [w[:7] for w in result["warnings"]] == ["Page 2:", "Page 3:"]
    assert all(f'Left blank by the saved selectors: "{name}"' in w for w in result["warnings"])
    assert all(r[name] is None for r in result["data"])


# ── a site that blocks the browser ──────────────────────────────────────────


@pytest.fixture
def browsers(monkeypatch):
    """Run against a site that shows a check to each browser in ``blocked`` (one entry per launch)."""
    log = []

    class Site(PagedNavigator):
        def __init__(self, **options):
            self.name = options["browser"]

        async def __aenter__(self):
            log.append(f"open {self.name}")
            self.blocked = Site.blocked.pop(0) if Site.blocked else False
            if self.blocked == "no start":
                raise RuntimeError("Camoufox couldn't start")
            return self

        async def __aexit__(self, *_):
            log.append(f"close {self.name}")

        async def fetch(self, url, **_):
            if self.blocked == "captcha":
                return "<main><h1>Verify you are human</h1></main>"
            if self.blocked is True or self.blocked == url:
                raise pipeline_module.BlockedError(f"{self.name} was blocked")
            return self.pages[url]

    def go(blocked, installed=True, replies=(names("a", 1), names("b", 1), names("c", 1)), max_pages=1, browser="chromium"):
        Site.blocked, Site.pages = list(blocked), SITE
        monkeypatch.setattr(pipeline_module, "Navigator", Site)
        monkeypatch.setattr(pipeline_module, "camoufox_installed", lambda: installed)
        p = ScraperPipeline(api_key="test-key")
        p._brain = FakeBrain(replies)
        events = []
        result = asyncio.run(p.run("https://site.test/1", "name (string)", on_event=events.append, max_pages=max_pages, browser=browser))
        return result, [e for e in events if e["type"] == "browser_switched"]

    go.log = log
    return go


@pytest.mark.parametrize("block", [True, "captcha"])
def test_a_blocked_page_is_read_in_camoufox_and_the_result_says_so(browsers, block):
    result, switches = browsers([block])

    assert result["items_count"] == 1
    assert browsers.log == ["open chromium", "close chromium", "open camoufox", "close camoufox"]  # never two at once
    assert [(s["page"], s["browser"], s["again"]) for s in switches] == [(1, "camoufox", False)]
    assert result["warnings"] == ["The site blocked the normal browser, so the stealth browser (Camoufox) was used."]


@pytest.mark.parametrize("block", [True, "captcha"])
def test_camoufox_gets_one_fresh_launch_and_then_the_run_stops(browsers, block):
    assert browsers([block, block])[0]["items_count"] == 1
    browsers.log.clear()
    with pytest.raises(pipeline_module.BlockedError):
        browsers([block] * 9)
    assert browsers.log.count("open camoufox") == browsers.log.count("close camoufox") == 2


def test_the_rest_of_the_run_stays_on_camoufox(browsers):
    result, switches = browsers(["https://site.test/2"], max_pages=3)

    assert result["pages_scraped"] == 3 and len(switches) == 1
    assert browsers.log == ["open chromium", "close chromium", "open camoufox", "close camoufox"]
    assert result["warnings"] == ["The site blocked the normal browser, so the stealth browser (Camoufox) was used from page 2 on."]


def test_without_camoufox_the_first_message_is_kept(browsers):
    with pytest.raises(pipeline_module.BlockedError, match="chromium was blocked"):
        browsers([True], installed=False)
    assert browsers.log == ["open chromium", "close chromium"]


def test_a_camoufox_that_cannot_start_leaves_the_first_message(browsers):
    with pytest.raises(pipeline_module.BlockedError, match="chromium was blocked"):
        browsers([True, "no start"])


def test_a_later_page_blocked_everywhere_keeps_the_pages_before_it(browsers):
    result, _ = browsers(["https://site.test/2"] * 3, max_pages=3)

    assert result["pages_scraped"] == 1
    assert any("Stopped after page 1" in w for w in result["warnings"])


def test_camoufox_asked_for_by_the_user_is_no_switch(browsers):
    result, switches = browsers([True], browser="camoufox")

    assert result["warnings"] == [] and [s["again"] for s in switches] == [True]


def test_other_errors_do_not_open_another_browser(browsers, monkeypatch):
    monkeypatch.setitem(SITE, "https://site.test/1", None)  # makes reading the page fail
    with pytest.raises(Exception) as e:
        browsers([])
    assert not isinstance(e.value, pipeline_module.BlockedError)
    assert browsers.log == ["open chromium", "close chromium"]


# ── going on with a run that stopped early ───────────────────────────────────

LONG = {
    "https://site.test/1": page_html("one", "/2"),
    "https://site.test/2": page_html("two", "/3"),
    "https://site.test/3": page_html("three", "/4"),
    "https://site.test/4": page_html("four"),
}


def go_on(monkeypatch, pages, replies, url, **options):
    PagedNavigator.pages = pages
    monkeypatch.setattr(pipeline_module, "Navigator", PagedNavigator)
    p = ScraperPipeline(api_key="test-key")
    p._brain = FakeBrain(replies)
    events = []
    return asyncio.run(p.run(url, "name (string)", on_event=events.append, **{"max_pages": 4, **options})), events


def test_a_stopped_run_goes_on_with_its_page_and_record_numbers(monkeypatch):
    result, events = go_on(monkeypatch, LONG, ['[{"name": "three"}]', '[{"name": "four"}]'], "https://site.test/3",
                           start_page=3, start_items=2)

    assert result["data"] == [{"name": "three"}, {"name": "four"}] and result["pages_scraped"] == 2
    done = [e for e in events if e["type"] == "page_done"]
    assert [(e["page"], e["total_items"]) for e in done] == [(3, 3), (4, 4)]
    assert done[0]["next_url"] == "https://site.test/4" and "next_url" not in done[1]


def test_the_page_limit_still_counts_from_page_1(monkeypatch):
    result, _ = go_on(monkeypatch, LONG, ['[{"name": "three"}]'], "https://site.test/3", start_page=3, max_pages=3)
    assert result["pages_scraped"] == 1

    with pytest.raises(ValueError, match="past the limit of 2 pages"):
        go_on(monkeypatch, LONG, [], "https://site.test/3", start_page=3, max_pages=2)


def test_a_copy_of_a_page_read_before_the_stop_is_skipped(monkeypatch):
    _, events = go_on(monkeypatch, LONG, ['[{"name": "one"}]', '[{"name": "two"}]'], "https://site.test/1", max_pages=2)
    seen = [e["fingerprint"] for e in events if e["type"] == "page_done"]
    copies = {**LONG, "https://site.test/3": LONG["https://site.test/1"].replace("/2", "/4")}  # page 1 again

    result, events = go_on(monkeypatch, copies, ['[{"name": "four"}]'], "https://site.test/3",
                           start_page=3, seen_pages=seen)
    assert result["data"] == [{"name": "four"}] and result["pages_scraped"] == 1
    assert [e["url"] for e in events if e["type"] == "page_skipped"] == ["https://site.test/3"]


def test_it_is_not_led_back_to_an_address_from_before_the_stop(monkeypatch):
    loop = {**LONG, "https://site.test/3": page_html("three", "/1")}
    result, _ = go_on(monkeypatch, loop, ['[{"name": "three"}]'], "https://site.test/3",
                      start_page=3, visited=["https://site.test/1", "https://site.test/2"])
    assert result["pages_scraped"] == 1


def test_a_failed_later_page_says_where_to_go_on(monkeypatch):
    broken = {**LONG, "https://site.test/2": page_html("two", "/boom")}
    result, _ = go_on(monkeypatch, broken, ['[{"name": "one"}]', '[{"name": "two"}]'], "https://site.test/1")
    assert result["stopped_at"] == {"page": 3, "url": "https://site.test/boom"}

    result, _ = go_on(monkeypatch, LONG, [f'[{{"name": "{n}"}}]' for n in ("one", "two", "three", "four")], "https://site.test/1")
    assert result["stopped_at"] is None


def test_a_run_stopped_by_robots_txt_is_not_offered_to_go_on(monkeypatch):
    class Robots:
        def __init__(self, **_):
            pass

        async def check(self, url):
            if url.endswith("/2"):
                raise pipeline_module.RobotsDisallowed("robots.txt asks bots not to read /2. Markpull stopped.")

    monkeypatch.setattr(pipeline_module, "RobotsChecker", Robots)
    result, _ = go_on(monkeypatch, LONG, ['[{"name": "one"}]'], "https://site.test/1")
    assert result["pages_scraped"] == 1 and result["stopped_at"] is None


def test_when_the_first_new_page_fails_the_run_fails(monkeypatch):
    with pytest.raises(RuntimeError, match="ERR_CONNECTION_RESET"):
        go_on(monkeypatch, LONG, [], "https://site.test/boom", start_page=3)
