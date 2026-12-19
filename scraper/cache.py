"""
cache.py
~~~~~~~~
Disk cache for extraction results, so reading the same page text for the
same fields twice doesn't spend model tokens twice.

The key is a hash of the exact text sent, the fields asked for, the preferred
model and the extraction prompt, so a changed page, request or prompt never
gets an old answer. Only clean results are stored (see the pipeline).
"""

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import diskcache

#: Where results are kept unless ``MARKPULL_CACHE_DIR`` says otherwise.
DEFAULT_DIR = Path(__file__).resolve().parent.parent / ".cache" / "markpull"
TTL_SECONDS = 7 * 24 * 3600
SIZE_LIMIT = 200 * 1024 * 1024


class ExtractionCache:
    def __init__(self, directory: str | os.PathLike | None = None, ttl: int = TTL_SECONDS) -> None:
        path = directory or os.environ.get("MARKPULL_CACHE_DIR") or DEFAULT_DIR
        self._cache = diskcache.Cache(str(path), size_limit=SIZE_LIMIT)
        self._ttl = ttl

    @staticmethod
    def key(*, text: str, schema: str, expect_list: bool, part: tuple[int, int] | None,
            model: str, prompt: str) -> str:
        parts = [text, schema, str(expect_list), str(part), model, prompt]
        return hashlib.sha256("\x00".join(parts).encode("utf-8")).hexdigest()

    def get(self, key: str) -> Any | None:
        stored = self._cache.get(key)
        if stored is None:
            return None
        try:
            return json.loads(stored)
        except ValueError:
            return None

    def set(self, key: str, value: Any) -> None:
        self._cache.set(key, json.dumps(value, ensure_ascii=False), expire=self._ttl)

    def close(self) -> None:
        self._cache.close()
