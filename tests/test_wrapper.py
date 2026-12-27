import re

import pytest

from scraper.wrapper import Wrapper, WrapperStore, agreement, apply, learn

TYPES = {"title": "string", "price": "float", "stock": "int", "rating": "string", "tags": "list"}


def card(i, title, price, stock, rating, tags, extra=""):
    lis = "".join(f'<li class="tag">{t}</li>' for t in tags)
    return (
        f'<article class="item"><a href="/i/{i}" title="{title}">{title[:8]}…</a>'
        f'<div><p class="cost">£{price:,.2f}</p><span class="left">{stock} left</span></div>'
        f'<p class="stars {rating}"></p><ul>{lis}</ul>{extra}</article>'
    )


def page(rows, wrap=lambda body: f'<div id="list">{body}</div>'):
    return f"<html><body>{wrap(''.join(card(i, *r) for i, r in enumerate(rows)))}</body></html>"


ROWS_A = [
    ("The Alpha 1984 Story", 12.5, 3, "One", ["a", "b"]),
    ("Beta Release", 1204.0, 25, "Two", []),
    ("Gamma Rays", 7.25, 1, "Three", ["c"]),
    ("Delta Force 2", 99.99, 140, "Four", ["a"]),
    ("Epsilon", 5.0, 9, "Five", ["d", "e", "f"]),
]
ROWS_B = [
    ("Zeta Potential", 3.5, 8, "Five", ["x"]),
    ("Eta Carinae 2000", 2210.75, 2, "One", ["y", "z"]),
    ("Theta", 18.0, 61, "Two", []),
    ("Iota Subscript", 0.99, 4, "Three", ["q"]),
]


def records(rows):
    return [{"title": t, "price": p, "stock": s, "rating": r, "tags": g} for t, p, s, r, g in rows]


def learned(rows=ROWS_A, recs=None, types=TYPES):
    wrapper, why = learn(page(rows), recs or records(rows), types)
    assert wrapper is not None, why
    return wrapper


def test_a_wrapper_learned_on_one_page_reads_another_exactly():
    wrapper = learned()
    got, why = apply(page(ROWS_B), wrapper)
    assert why is None
    assert got == records(ROWS_B)


def stock_page(*stocks):
    return page([(f"Item number {i}", 1.0 + i, s, "One", ["a"]) for i, s in enumerate(stocks)])


def test_a_whole_number_field_keeps_the_decimals_it_reads():
    got, why = apply(stock_page(3, 4.5, 7), learned())
    assert why is None
    assert [r["stock"] for r in got] == [3, 4.5, 7]


@pytest.mark.parametrize("text", ["1.299", "2.000", "1.049,50", "1.234.567"])
def test_dots_that_can_be_thousands_are_left_to_the_model(text):
    got, why = apply(stock_page(3, text, 7), learned())
    assert got is None
    assert "stock" in why and text in why


def test_types_follow_the_request_not_the_text():
    got, _ = apply(page(ROWS_B), learned())
    assert isinstance(got[0]["stock"], int) and isinstance(got[0]["price"], float)
    assert got[1]["price"] == 2210.75  # thousands separator and currency sign


def test_fields_are_read_from_attributes_and_class_names():
    spec = learned().fields
    assert spec["title"]["get"] == "attr:title"  # the visible text is shortened
    assert spec["rating"]["get"].startswith("class_extra:")


def test_the_tightest_element_is_chosen_not_a_wrapper_that_contains_the_value():
    # "The Alpha 1984 Story" puts a number in the title; price must still come from its own element.
    got, _ = apply(page(ROWS_B), learned())
    assert [r["price"] for r in got] == [3.5, 2210.75, 18.0, 0.99]


def test_a_missing_optional_field_reads_as_none_and_a_list_may_be_empty():
    wrapper = learned()
    rows = ROWS_B * 3 + [("Kappa", 1.0, 1, "One", [])]  # 13 records, one without a price
    html = page(rows).replace('<p class="cost">£1.00</p>', "")
    got, why = apply(html, wrapper)
    assert why is None
    assert got[12]["price"] is None and got[2]["tags"] == []


def test_it_still_learns_when_a_few_of_the_models_values_are_wrong():
    recs = records(ROWS_A * 3)  # 15 records
    html = page(ROWS_A * 3)
    recs[2]["price"] = 999999.0
    recs[7]["title"] = "invented"
    wrapper, why = learn(html, recs, TYPES)
    assert wrapper is not None, why
    got, _ = apply(page(ROWS_B), wrapper)
    assert got == records(ROWS_B)


def test_a_page_with_another_structure_is_refused():
    wrapper = learned()
    other = "<html><body>" + "".join(f"<div class='row'><b>{i}</b></div>" for i in range(5)) + "</body></html>"
    got, why = apply(other, wrapper)
    assert got is None and "item blocks" in why


def test_renamed_classes_are_refused_and_never_return_wrong_values():
    wrapper = learned()
    html = page(ROWS_B).replace('class="item"', 'class="entry"')
    got, why = apply(html, wrapper)
    assert got is None and why


def test_a_field_that_stops_being_filled_is_refused():
    wrapper = learned()
    html = re.sub(r'<span class="left">.*?</span>', "", page(ROWS_B))
    got, why = apply(html, wrapper)
    assert got is None and "stock" in why


def test_a_renamed_class_the_selector_does_not_need_still_reads_correctly():
    html = page(ROWS_B).replace('class="left"', 'class="remaining"')
    got, why = apply(html, learned())
    assert why is None and got == records(ROWS_B)


def test_a_yes_no_field_is_never_wrapped():
    recs = [dict(r, remote=True) for r in records(ROWS_A)]
    wrapper, why = learn(page(ROWS_A), recs, {**TYPES, "remote": "bool"})
    assert wrapper is None and "yes/no" in why


def test_values_that_are_not_on_the_page_are_refused():
    recs = records(ROWS_A)
    for r in recs:
        r["rating"] = "excellent"  # the model's own wording, nowhere in the HTML
    wrapper, why = learn(page(ROWS_A), recs, TYPES)
    assert wrapper is None


def test_too_few_records_to_learn_from():
    wrapper, why = learn(page(ROWS_A[:2]), records(ROWS_A[:2]), TYPES)
    assert wrapper is None and "too few" in why


def test_types_are_guessed_from_the_values_when_not_given():
    wrapper, why = learn(page(ROWS_A), records(ROWS_A))
    assert wrapper is not None, why
    assert wrapper.fields["stock"]["type"] == "int" and wrapper.fields["price"]["type"] == "num"


def test_store_round_trips_and_keys_by_site_and_request(tmp_path):
    store = WrapperStore(tmp_path)
    wrapper = learned()
    key = WrapperStore.key("https://shop.example/page/1", "Each item: title (string)")
    assert store.get(key) is None
    store.set(key, wrapper)
    assert store.get(key).to_dict() == wrapper.to_dict()
    assert key == WrapperStore.key("https://SHOP.example/other/path", "Each item: title (string)")
    assert key != WrapperStore.key("https://other.example/", "Each item: title (string)")
    assert key != WrapperStore.key("https://shop.example/", "Each item: price (float)")
    store.delete(key)
    assert store.get(key) is None


def test_a_wrapper_learned_for_other_types_is_not_used(tmp_path):
    store = WrapperStore(tmp_path)
    store.set("k", learned())
    assert store.get("k", TYPES) is not None
    assert store.get("k", {**TYPES, "stock": "string"}) is None


def test_an_older_wrapper_without_types_is_used_only_when_its_fields_match(tmp_path):
    store = WrapperStore(tmp_path)
    old = learned()
    old.types = None
    store.set("k", old)
    assert store.get("k", TYPES) is not None
    assert store.get("k", {"price": "float"}) is not None  # the other fields had no type in the request
    assert store.get("k", {**TYPES, "price": "string"}) is None
    # A phone number asked for as a number came back empty, so it was left blank.
    old.fill["phone"] = 0.0
    store.set("k", old)
    assert store.get("k", {**TYPES, "phone": "string"}) is None


def test_a_damaged_stored_wrapper_reads_as_a_miss(tmp_path):
    store = WrapperStore(tmp_path)
    store._cache.set("k", "{not json")
    store._cache.set("j", '{"item": 1}')
    assert store.get("k") is None and store.get("j") is None


# ── health, history and agreement ────────────────────────────────────────────


def test_health_is_the_share_of_attempts_that_went_well():
    w = learned()
    assert w.health == 1.0 and not w.failing
    w.uses, w.rejects, w.drifts = 6, 2, 0
    assert w.health == 0.75 and not w.failing
    w.uses, w.rejects, w.drifts = 1, 2, 1
    assert w.health == 0.25 and w.failing


def test_a_few_failures_alone_do_not_retire_a_wrapper():
    w = learned()
    w.uses, w.rejects = 0, 2
    assert w.health == 0.0 and not w.failing  # under RETIRE_AFTER attempts: may just be odd pages


def test_stats_and_the_wrapper_it_replaced_survive_storage(tmp_path):
    old, new = learned(), learned(ROWS_B * 2, records(ROWS_B * 2))
    new.uses, new.rejects, new.drifts = 4, 1, 1
    new.replacing(old)
    store = WrapperStore(tmp_path)
    store.set("k", new)
    back = store.get("k")
    assert (back.uses, back.rejects, back.drifts) == (4, 1, 1)
    assert Wrapper.from_dict(back.previous).to_dict() == {**old.to_dict(), "previous": None}
    assert back.previous["previous"] is None  # history is one step deep


def test_agreement_counts_values_in_page_order():
    w = learned()
    mine = records(ROWS_A)
    assert agreement(w, mine, records(ROWS_A)) == 1.0
    other = records(ROWS_A)
    other[0]["price"] = 1.0
    assert agreement(w, mine, other) == pytest.approx(1 - 1 / (5 * 5))


def test_agreement_treats_missing_and_empty_as_the_same_and_extra_records_as_wrong():
    w = learned()
    a, b = records(ROWS_A), records(ROWS_A)
    a[1]["tags"], b[1]["tags"] = [], None
    a[2]["price"], b[2]["price"] = None, ""
    assert agreement(w, a, b) == 1.0
    assert agreement(w, a, b[:4]) == pytest.approx(4 / 5)  # one record the other side lacks
    assert agreement(w, [], []) == 1.0


# ── text the page shows cut off ──────────────────────────────────────────────

LONG = [
    "Sapiens: A Brief History of Humankind",
    "Short one",
    "The Dirty Little Secrets of Getting Your Dream Job",
    "Chase Me (Paris Nights #2)",
    "Birdsong: A Story in Pictures and Words",
    "Tiny",
]


def cut(title):
    return title if len(title) <= 24 else title[:21].rstrip() + " ..."


def cut_page(titles, prices=None):
    cards = "".join(
        f'<article class="book"><h3><a href="/b/{i}" title="{t}">{cut(t)}</a></h3><p class="cost">£{(prices or [1.5 + i for i in range(len(titles))])[i]:.2f}</p></article>'
        for i, t in enumerate(titles)
    )
    return f"<html><body>{cards}</body></html>"


CUT_TYPES = {"title": "string", "price": "float"}


def test_a_title_the_model_copied_cut_off_is_read_in_full_from_the_attribute():
    # the model wrote what the page shows: "Sapiens: A Brief ...", with the full title only in the attribute
    recs = [{"title": cut(t), "price": 1.5 + i} for i, t in enumerate(LONG)]
    wrapper, why = learn(cut_page(LONG), recs, CUT_TYPES)
    assert wrapper is not None, why
    assert wrapper.fields["title"]["get"] == "attr:title"

    other = ["Foolproof Preserving: A Guide to Small Batch Jams", "Ok", "A Very Long Title Indeed, Truly Long"]
    got, why = apply(cut_page(other + ["Four four four four four four"]), wrapper)
    assert why is None
    assert [r["title"] for r in got][:3] == other  # not "Foolproof Preserving: ..."


def test_titles_that_were_never_cut_still_read_the_same_way():
    titles = ["Alpha beta gamma", "Delta epsilon", "Zeta eta theta", "Iota kappa"]
    recs = [{"title": t, "price": 1.5 + i} for i, t in enumerate(titles)]
    wrapper, why = learn(cut_page(titles), recs, CUT_TYPES)
    assert wrapper is not None, why
    got, _ = apply(cut_page(["Lambda mu nu", "Xi omicron", "Pi rho sigma"]), wrapper)
    assert [r["title"] for r in got] == ["Lambda mu nu", "Xi omicron", "Pi rho sigma"]


def test_a_cut_off_model_value_agrees_with_the_longer_text_it_began():
    w = learned()
    full = records(ROWS_A)
    short = records(ROWS_A)
    short[0]["title"] = "The Alpha 1984 ..."
    assert agreement(w, full, short) == 1.0


def test_a_cut_off_value_does_not_agree_with_different_or_shorter_text():
    w = learned()
    full = records(ROWS_A)
    wrong = records(ROWS_A)
    wrong[0]["title"] = "Something else entire ..."
    assert agreement(w, full, wrong) < 1.0
    tiny = records(ROWS_A)
    tiny[0]["title"] = "A ..."  # too little before the dots to say what it was cut from
    assert agreement(w, full, tiny) < 1.0


# ── class names, cut-off titles and empty columns seen on real sites ─────────


def test_class_names_that_are_not_plain_css_can_be_learned():
    def odd(rows):
        cards = "".join(
            f'<div class="md:w-1/2 #3a3247"><b class="p-2.5 [&>a]:x">{t}</b><i class="#585163">£{p}</i></div>' for t, p in rows
        )
        return f"<main>{cards}</main>"

    first, second = [("Alpha", 1.5), ("Beta", 2.5), ("Gamma", 3.5)], [("Delta", 4.5), ("Zeta", 5.5), ("Eta", 6.5)]
    wrapper, why = learn(odd(first), [{"title": t, "price": p} for t, p in first], {"title": "string", "price": "float"})

    assert why == "ok"
    assert apply(odd(second), wrapper) == ([{"title": t, "price": p} for t, p in second], None)


def short_titles(rows):
    """Titles cut off only when they are long, with the full one in ``title``."""
    return "<main>" + "".join(
        f'<div class="card"><a title="{t}">{t if len(t) < 16 else t[:12] + "..."}</a><b>{n} left</b></div>' for t, n in rows
    ) + "</main>"


def test_a_title_cut_off_only_on_a_later_page_is_read_in_full():
    first = [("Packard 255", 1), ("Aspire E1", 2), ("ThinkPad X1", 3)]  # none is long enough to be cut
    second = [("Aspire A515-51-5654", 4), ("Latitude 5480", 5), ("VivoBook Max Pro", 6)]
    wrapper, _ = learn(short_titles(first), [{"title": t, "left": n} for t, n in first], {"title": "string", "left": "int"})

    assert apply(short_titles(second), wrapper)[0] == [{"title": t, "left": n} for t, n in second]


def test_cut_off_text_is_kept_when_the_title_attribute_says_something_else():
    html = '<main>' + '<div class="card"><a title="Open this page">A very long na...</a></div>' * 3 + "</main>"
    wrapper = Wrapper("div.card", {"name": {"sel": "a", "get": "text", "type": "str"}}, {"name": 1.0}, 3)

    assert apply(html, wrapper)[0][0] == {"name": "A very long na..."}


def games(rows):
    return "<table>" + "".join(
        f'<tr class="team"><td class="name">{n}</td><td class="ot">{"" if o is None else o}</td><td class="wins">{w}</td></tr>'
        for n, o, w in rows
    ) + "</table>"


GAME_TYPES = {"name": "string", "ot": "int", "wins": "int"}


def game_records(rows):
    return [{"name": n, "ot": o, "wins": w} for n, o, w in rows]


def test_a_column_empty_everywhere_is_left_blank_and_the_others_are_learned():
    first = [("Bruins", None, 44), ("Sabres", None, 31), ("Flames", None, 46)]
    wrapper, why = learn(games(first), game_records(first), GAME_TYPES)
    got, _ = apply(games([("Wings", None, 34), ("Oilers", None, 37), ("Kings", None, 45)]), wrapper)

    assert why == "ok" and wrapper.blank == ["ot"]
    assert [list(r) for r in got] == [["name", "ot", "wins"]] * 3  # the order asked for
    assert got[0] == {"name": "Wings", "ot": None, "wins": 34}


def test_a_blank_column_survives_storage_and_disagrees_once_the_model_reads_values_there():
    first = [("Bruins", None, 44), ("Sabres", None, 31), ("Flames", None, 46)]
    wrapper = Wrapper.from_dict(learn(games(first), game_records(first), GAME_TYPES)[0].to_dict())
    later = [("Wings", 7, 34), ("Oilers", 8, 37), ("Kings", 9, 45)]
    got, _ = apply(games(later), wrapper)

    assert wrapper.blank == ["ot"]
    assert agreement(wrapper, got, game_records(later)) == pytest.approx(2 / 3)
    assert agreement(wrapper, game_records(first), game_records(first)) == 1.0


def test_records_with_no_values_at_all_teach_nothing():
    rows = [("", None, None)] * 3
    assert learn(games(rows), [{"name": None, "ot": None, "wins": None}] * 3, GAME_TYPES)[0] is None
