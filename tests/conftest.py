import pytest

from scraper import pipeline as pipeline_module


class AllowAll:
    """Stands in for the robots.txt check so tests never touch the network."""

    def __init__(self, **_):
        pass

    async def check(self, url):
        return None

    def crawl_delay(self, url):
        return None


@pytest.fixture(autouse=True)
def isolated_robots_and_cache(monkeypatch, tmp_path):
    """No real robots.txt fetches, and each test gets its own empty cache."""
    monkeypatch.setattr(pipeline_module, "RobotsChecker", AllowAll)
    monkeypatch.setenv("MARKPULL_CACHE_DIR", str(tmp_path / "cache"))
    # Tests use made-up hosts and data: URLs; test_safety.py turns the check back on.
    monkeypatch.setenv("MARKPULL_ALLOW_PRIVATE", "1")
    # The developer's own .env may name another AI service.
    for name in ("URL", "KEY", "MODELS", "MAX_TOKENS"):
        monkeypatch.delenv(f"MARKPULL_AI_{name}", raising=False)
