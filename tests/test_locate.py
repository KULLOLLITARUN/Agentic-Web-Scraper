from scraper.locate import find_links, locate_records


def card_page(cards, extra_texts=()):
    """A list page: body > list > one card per entry, each card holding its texts.

    *cards* is a list of text lists. Cards are 200x300, stacked vertically.
    """
    els = [{"p": -1, "x": 0, "y": 0, "w": 1000, "h": 400 * len(cards) + 400}]  # body
    els.append({"p": 0, "x": 100, "y": 0, "w": 800, "h": 400 * len(cards)})  # list
    texts = []
    for n, card_texts in enumerate(cards):
        card = len(els)
        els.append({"p": 1, "x": 100, "y": 400 * n, "w": 200, "h": 300})
        for k, t in enumerate(card_texts):
            line = len(els)
            els.append({"p": card, "x": 110, "y": 400 * n + 20 * k, "w": 180, "h": 18})
            texts.append({"t": t, "e": line})
    for t in extra_texts:
        texts.append({"t": t, "e": 0})
    return {"els": els, "texts": texts}


BOOKS = [
    ["A Light in the ...", "£51.77", "In stock"],
    ["Tipping the Velvet", "£53.74", "In stock"],
    ["Soumission", "£50.10", "In stock"],
]


def test_each_record_gets_its_card():
    records = [
        {"title": "A Light in the Attic", "price": 51.77},  # shortened on the page
        {"title": "Tipping the Velvet", "price": 53.74},
        {"title": "Soumission", "price": 50.10},
    ]
    boxes = locate_records(records, card_page(BOOKS))

    assert [boxes[i]["y"] for i in range(3)] == [0, 400, 800]
    assert all(b["w"] == 200 and b["h"] == 300 for b in boxes.values())


def test_look_alike_records_get_different_cards():
    page = card_page([
        ["AI / ML Engineer", "Accenture", "2-5 Yrs", "nlp"],
        ["AI / ML Engineer", "Accenture", "5-10 Yrs", "vision"],
        ["AI / ML Engineer", "Accenture", "12-17 Yrs", "chatbot"],
    ])
    records = [
        {"title": "AI / ML Engineer", "company": "Accenture", "experience": "12-17 Yrs", "skills": ["chatbot"]},
        {"title": "AI / ML Engineer", "company": "Accenture", "experience": "2-5 Yrs", "skills": ["nlp"]},
        {"title": "AI / ML Engineer", "company": "Accenture", "experience": "5-10 Yrs", "skills": ["vision"]},
    ]
    boxes = locate_records(records, page)

    assert boxes[0]["y"] == 800 and boxes[1]["y"] == 0 and boxes[2]["y"] == 400


def test_record_not_on_the_page_gets_no_box():
    records = [{"title": "Soumission", "price": 50.10}, {"title": "Not There", "price": 9.99}]
    boxes = locate_records(records, card_page(BOOKS))

    assert set(boxes) == {0}


def test_one_matching_value_is_not_enough():
    # Only the price matches (and it's in a sidebar too): don't guess.
    records = [{"title": "Something Else", "price": 51.77}]
    assert locate_records(records, card_page(BOOKS, extra_texts=["£51.77"])) == {}


def test_page_without_repeated_blocks_gets_nothing():
    page = {"els": [{"p": -1, "x": 0, "y": 0, "w": 800, "h": 600}], "texts": [{"t": "Soumission £50.10", "e": 0}]}
    assert locate_records([{"title": "Soumission", "price": 50.10}], page) == {}


def test_no_layout_means_no_boxes():
    assert locate_records([{"a": "b"}], None) == {}


def with_links(page, links, url="https://shop.test/list"):
    """Add ``<a>`` elements: *links* is ``[(card number, text, href)]``; text "" wraps the card."""
    page = {**page, "links": [], "url": url}
    cards = [e for e, el in enumerate(page["els"]) if el["p"] == 1]
    for card_no, text, href in links:
        card = cards[card_no]
        if text:
            e = len(page["els"])
            page["els"].append({"p": card, "x": 110, "y": 0, "w": 50, "h": 18})
        else:
            # An <a> around the whole card: the card's new parent.
            e = len(page["els"])
            page["els"].append({**page["els"][card], "p": 1})
            page["els"][card]["p"] = e
        page["links"].append({"h": href, "e": e, "t": text})
    return page


def test_record_link_is_the_one_named_after_it():
    page = with_links(card_page(BOOKS), [
        (1, "Add to basket", "https://shop.test/basket/add?id=2"),
        (1, "Tipping the Velvet", "https://shop.test/tipping-the-velvet"),
    ])
    boxes = locate_records([{"title": "Tipping the Velvet", "price": 53.74}], page)

    assert boxes[0]["href"] == "https://shop.test/tipping-the-velvet"


def test_link_around_the_card_counts():
    page = with_links(card_page(BOOKS), [(2, "", "https://shop.test/soumission")])
    boxes = locate_records([{"title": "Soumission", "price": 50.10}], page)

    assert boxes[0]["href"] == "https://shop.test/soumission"


def test_action_and_self_links_are_skipped():
    page = with_links(card_page(BOOKS), [
        (0, "upvote", "https://news.test/vote?id=1&how=up"),
        (0, "top", "https://shop.test/list#top"),
    ])
    boxes = locate_records([{"title": "A Light in the Attic", "price": 51.77}], page)

    assert "href" not in boxes[0]


def test_links_in_other_cards_are_not_used():
    page = with_links(card_page(BOOKS), [(0, "A Light in the ...", "https://shop.test/a-light")])
    boxes = locate_records([{"title": "Soumission", "price": 50.10}], page)

    assert "href" not in boxes[0]


def test_a_title_too_short_to_search_for_still_names_its_link():
    page = with_links(card_page([["It", "Stephen King", "4.25"], *BOOKS]), [
        (0, "Stephen King", "https://shop.test/author/king"),
        (0, "It", "https://shop.test/it"),
    ])
    # The author's link comes first here, so both are named after the record: the first wins.
    boxes = locate_records([{"title": "It", "author": "Stephen King", "rating": 4.25}], page)
    assert boxes[0]["href"] == "https://shop.test/author/king"

    page["links"].reverse()
    boxes = locate_records([{"title": "It", "author": "Stephen King", "rating": 4.25}], page)
    assert boxes[0]["href"] == "https://shop.test/it"


# ── links from the HTML alone ────────────────────────────────────────────────

PAGE = "https://shop.test/list?page=2"


def tiles(*cards, head=""):
    return f"<html><head>{head}</head><body><div>{''.join(f'<article class=book>{c}</article>' for c in cards)}</div></body></html>"


def tile(title, price, href):
    return f'<a href="/login">Log in</a><h2><a href="{href}">{title}</a></h2><p>{price}</p><a href="/cart/{href}">Add</a>'


SHOP = [tile("Attic", "£51.77", "attic"), tile("Velvet", "£53.74", "/b/velvet"), tile("Soumission", "£50.10", "https://other.test/s")]
ROWS = [{"title": "Attic", "price": 51.77}, {"title": "Velvet", "price": 53.74}, {"title": "Soumission", "price": 50.10}]


def test_links_are_found_in_the_html():
    assert find_links(ROWS, tiles(*SHOP), PAGE) == {
        0: "https://shop.test/attic", 1: "https://shop.test/b/velvet", 2: "https://other.test/s"}


def test_a_base_address_in_the_page_counts():
    assert find_links(ROWS, tiles(*SHOP, head='<base href="/shop/">'), PAGE)[0] == "https://shop.test/shop/attic"


def test_a_short_title_is_matched_whole():
    cards = [f'<a href="/{t}">{t}</a> by <a href="/king">Stephen King</a> <i>{r}</i>' for t, r in (("It", 4.25), ("Carrie", 3.99), ("Misery", 4.21))]
    rows = [{"title": t, "author": "Stephen King", "rating": r} for t, r in (("It", 4.25), ("Carrie", 3.99), ("Misery", 4.21))]
    assert find_links(rows, tiles(*cards), PAGE) == {0: "https://shop.test/It", 1: "https://shop.test/Carrie", 2: "https://shop.test/Misery"}


def test_look_alike_cards_keep_their_own_links():
    html = tiles(*(f'<a href="/job/{n}">Engineer</a><p>Accenture</p>' for n in range(3)))
    rows = [{"title": "Engineer", "company": "Accenture"}] * 3
    assert find_links(rows, html, PAGE) == {n: f"https://shop.test/job/{n}" for n in range(3)}


def test_a_link_around_the_card_is_used():
    cards = "".join(f'<li><a href="/{t}"><h2>{t}</h2><p>£{p}</p></a></li>' for t, p in (("Attic", 51.77), ("Velvet", 53.74), ("Soumission", "50.10")))
    assert find_links(ROWS, f"<body><ul>{cards}</ul></body>", PAGE)[1] == "https://shop.test/Velvet"


def test_no_link_is_better_than_a_wrong_one():
    assert find_links([{"title": "Not here", "price": 53.74}], tiles(*SHOP), PAGE) == {}  # only one value matches
    assert find_links(ROWS, "<body><p>Attic £51.77 <a href='/x'>Attic</a></p></body>", PAGE) == {}  # no list
    rows = tiles(*("<td>Bruins</td><td>1990</td>" for _ in range(3)))
    assert find_links([{"team": "Bruins", "year": 1990}], rows, PAGE) == {}  # no links at all
    # One value, and the card's only link is about something else.
    cards = tiles(*(f"<p>{t}</p><a href='/help'>Help</a>" for t in ("Attic", "Velvet", "Soumission")))
    assert find_links(["Attic"], cards, PAGE) == {}
    assert find_links(ROWS, "", PAGE) == {} and find_links([], tiles(*SHOP), PAGE) == {}


def test_addresses_that_lead_nowhere_are_left_out():
    bad = [f'<a href="{h}">{t}</a><p>£{p}</p>' for h, t, p in (("javascript:void(0)", "Attic", 51.77), ("#top", "Velvet", 53.74), ("http://[bad", "Soumission", "50.10"))]
    assert find_links(ROWS, tiles(*bad), PAGE) == {}
