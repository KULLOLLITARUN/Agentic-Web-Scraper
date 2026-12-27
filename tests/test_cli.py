import asyncio
import json

import pytest

import cli

RESULT = {
    "data": [{"title": "a"}, {"title": "b"}],
    "items_count": 2,
    "pages_scraped": 1,
    "warnings": [],
}


class Recorder:
    """What the fake pipeline was given, and what it should answer."""

    def __init__(self):
        self.init = None
        self.run_args = None
        self.result = dict(RESULT)
        self.error = None


@pytest.fixture
def pipeline(monkeypatch):
    """Replace the real pipeline, so no test touches the network or a model."""
    recorder = Recorder()

    class FakePipeline:
        def __init__(self, **kwargs):
            recorder.init = kwargs

        async def run(self, url, schema, **kwargs):
            recorder.run_args = (url, schema, kwargs)
            if recorder.error is not None:
                raise recorder.error
            return recorder.result

    monkeypatch.setattr(cli, "ScraperPipeline", FakePipeline)
    return recorder


def run_main(monkeypatch, *args):
    monkeypatch.setattr("sys.argv", ["cli.py", *args])
    cli.main()


def scrape(**overrides):
    options = dict(
        url="https://example.com",
        schema="titles",
        max_retries=3,
        output_file=None,
        expect_list=True,
    )
    options.update(overrides)
    return asyncio.run(cli.run_scrape(**options))


# --- command line: how arguments reach the pipeline ---


def test_defaults_when_only_url_and_schema_are_given(monkeypatch, pipeline):
    run_main(monkeypatch, "https://example.com", "--schema", "get titles")

    assert pipeline.init == {
        "max_retries": 3,
        "use_cache": True,
        "respect_robots": True,
        "page_format": "text",
        "learn_selectors": False,
        "read_mode": None,
        "allow_bad_certs": False,
        "fast_pages": False,
    }
    url, schema, kwargs = pipeline.run_args
    assert (url, schema) == ("https://example.com", "get titles")
    assert kwargs == {"expect_list": True, "max_pages": 1, "browser": "chromium"}


def test_every_option_reaches_the_pipeline(monkeypatch, pipeline, tmp_path):
    out = tmp_path / "result.json"
    run_main(
        monkeypatch,
        "https://example.com",
        "--schema", "get titles",
        "--retries", "5",
        "--pages", "4",
        "--output", str(out),
        "--no-list",
        "--browser", "camoufox",
        "--format", "markdown",
        "--mode", "hybrid",
        "--learn",
        "--no-cache",
        "--ignore-robots",
        "--allow-bad-certs",
        "--fast-pages",
    )

    assert pipeline.init == {
        "max_retries": 5,
        "use_cache": False,
        "respect_robots": False,
        "page_format": "markdown",
        "learn_selectors": True,
        "read_mode": "hybrid",
        "allow_bad_certs": True,
        "fast_pages": True,
    }
    _, _, kwargs = pipeline.run_args
    assert kwargs == {"expect_list": False, "max_pages": 4, "browser": "camoufox"}
    assert json.loads(out.read_text(encoding="utf-8")) == RESULT["data"]


def test_short_options_match_the_long_ones(monkeypatch, pipeline, tmp_path):
    out = tmp_path / "short.json"
    run_main(monkeypatch, "https://example.com", "-s", "get titles", "-r", "2", "-p", "3", "-o", str(out))

    assert pipeline.init["max_retries"] == 2
    assert pipeline.run_args[2]["max_pages"] == 3
    assert out.exists()


@pytest.mark.parametrize(
    "args, complaint",
    [
        (["https://example.com"], "--schema"),
        (["https://example.com", "-s", "x", "--browser", "firefox"], "--browser"),
        (["https://example.com", "-s", "x", "--mode", "fast"], "--mode"),
        (["https://example.com", "-s", "x", "--format", "html"], "--format"),
        (["https://example.com", "-s", "x", "--retries", "many"], "--retries"),
        (["-s", "x"], "url"),
    ],
)
def test_bad_arguments_stop_with_a_usage_error(monkeypatch, pipeline, capsys, args, complaint):
    with pytest.raises(SystemExit) as stop:
        run_main(monkeypatch, *args)

    assert stop.value.code == 2
    assert complaint in capsys.readouterr().err
    assert pipeline.run_args is None  # nothing was scraped


# --- run_scrape: what the person sees and gets ---


def test_summary_shows_the_counts(pipeline, capsys):
    scrape()

    out = capsys.readouterr().out
    assert "Extraction Complete" in out
    assert "Items extracted:" in out
    assert "Pages read:" in out


def test_warnings_and_model_free_pages_are_shown(pipeline, capsys):
    pipeline.result = {
        **RESULT,
        "warnings": ["page 2 looked empty"],
        "selector_pages": [2, 3],
    }

    scrape()

    out = capsys.readouterr().out
    assert "page 2 looked empty" in out
    assert "2 page(s): 2, 3" in out


def test_no_file_is_written_unless_asked(pipeline, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    scrape()

    assert list(tmp_path.iterdir()) == []


def test_data_is_saved_to_the_output_file(pipeline, tmp_path, capsys):
    out = tmp_path / "saved.json"

    scrape(output_file=str(out))

    assert json.loads(out.read_text(encoding="utf-8")) == RESULT["data"]
    assert "Data saved" in capsys.readouterr().out


def test_non_ascii_data_is_saved_as_written(pipeline, tmp_path):
    pipeline.result = {**RESULT, "data": [{"name": "Zoë – 東京"}]}
    out = tmp_path / "unicode.json"

    scrape(output_file=str(out))

    assert json.loads(out.read_text(encoding="utf-8")) == [{"name": "Zoë – 東京"}]


def test_a_failed_run_reports_the_error_and_exits_with_1(pipeline, tmp_path, capsys):
    pipeline.error = RuntimeError("the page would not load")
    out = tmp_path / "never.json"

    with pytest.raises(SystemExit) as stop:
        scrape(output_file=str(out))

    assert stop.value.code == 1
    assert "the page would not load" in capsys.readouterr().out
    assert not out.exists()
