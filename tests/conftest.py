import pytest

from scraper import pipeline as pipeline_module


class AllowAll:
    """Stands in for the robots.txt check so tests never touch the network."""

    async def check(self, url):
        return None


@pytest.fixture(autouse=True)
def isolated_robots_and_cache(monkeypatch, tmp_path):
    """No real robots.txt fetches, and each test gets its own empty cache."""
    monkeypatch.setattr(pipeline_module, "RobotsChecker", AllowAll)
    monkeypatch.setenv("MARKPULL_CACHE_DIR", str(tmp_path / "cache"))
