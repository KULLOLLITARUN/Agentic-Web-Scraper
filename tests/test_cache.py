from scraper.cache import ExtractionCache

KEY = dict(text="t", schema="s", expect_list=True, part=None, model="m", prompt="p")


def test_round_trips_json_values(tmp_path):
    cache = ExtractionCache(tmp_path)
    key = ExtractionCache.key(**KEY)

    assert cache.get(key) is None
    cache.set(key, [{"name": "Zoë", "n": 1}])

    assert cache.get(key) == [{"name": "Zoë", "n": 1}]


def test_an_empty_list_is_a_hit_not_a_miss(tmp_path):
    cache = ExtractionCache(tmp_path)
    key = ExtractionCache.key(**KEY)
    cache.set(key, [])

    assert cache.get(key) == []


def test_survives_reopening(tmp_path):
    key = ExtractionCache.key(**KEY)
    first = ExtractionCache(tmp_path)
    first.set(key, {"a": 1})
    first.close()

    assert ExtractionCache(tmp_path).get(key) == {"a": 1}


def test_every_input_changes_the_key():
    base = ExtractionCache.key(**KEY)
    for field, other in [("text", "t2"), ("schema", "s2"), ("expect_list", False),
                         ("part", (1, 2)), ("model", "m2"), ("prompt", "p2")]:
        assert ExtractionCache.key(**{**KEY, field: other}) != base, field
