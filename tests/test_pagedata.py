import json

from bs4 import BeautifulSoup

from scraper.distiller import Distiller
from scraper.pagedata import described_items


def page(data, body: str) -> str:
    text = data if isinstance(data, str) else json.dumps(data)
    return f'<html><head><script type="application/ld+json">{text}</script></head><body>{body}</body></html>'


def distill(data, body: str, **options) -> str:
    return Distiller().distill(page(data, body), "https://shop.example/list", **options)


def item_list(*items) -> dict:
    return {"@type": "ItemList", "itemListElement": [{"@type": "ListItem", "position": i, "item": x} for i, x in enumerate(items, 1)]}


def notes(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("[page data:")]


def test_facts_are_added_right_after_the_item_they_describe():
    data = item_list(
        {"@type": "Event", "name": "Jazz Night", "startDate": "2027-01-03T19:00"},
        {"@type": "Event", "name": "Book Fair", "startDate": "2027-01-04T10:00"},
    )
    text = distill(data, "<div><h3>Jazz Night</h3><p>Tomorrow</p></div><div><h3>Book Fair</h3><p>Monday</p></div>")
    assert text.splitlines() == [
        "Jazz Night", "[page data: startDate 2027-01-03T19:00]", "Tomorrow",
        "Book Fair", "[page data: startDate 2027-01-04T10:00]", "Monday",
    ]


def test_a_page_without_described_items_is_unchanged():
    body = "<h3>Jazz Night</h3><p>Tomorrow</p>"
    assert distill({"@type": "WebSite", "name": "Jazz Night"}, body) == "Jazz Night\nTomorrow"


def test_items_that_are_not_on_the_page_are_left_out():
    text = distill(item_list({"@type": "Product", "name": "Hidden Lamp", "sku": "L-100"}), "<h3>Desk</h3>")
    assert text == "Desk"


def test_values_already_shown_near_the_item_are_not_repeated():
    data = {"@type": "Product", "name": "Lamp", "offers": {"@type": "Offer", "price": "51.77", "priceCurrency": "GBP"}}
    text = distill(data, "<div><h3>Lamp</h3><p>£51.77</p></div>")
    assert notes(text) == ["[page data: priceCurrency GBP]"]


def test_part_of_a_longer_number_does_not_count_as_shown():
    data = {"@type": "Product", "name": "Lamp", "offers": {"price": 151}}
    assert notes(distill(data, "<div><h3>Lamp</h3><p>Order no. 1512</p></div>")) == ["[page data: price 151]"]


def test_nested_facts_get_a_label_that_says_what_they_are():
    data = {
        "@type": "Product", "name": "Lamp", "brand": {"@type": "Brand", "name": "Lumo"},
        "offers": [{"@type": "Offer", "availability": "https://schema.org/InStock"}],
        "aggregateRating": {"ratingValue": 4.5, "bestRating": 5},
    }
    assert notes(distill(data, "<h1>Lamp</h1>")) == ["[page data: brand Lumo; availability InStock; ratingValue 4.5]"]


def test_offers_that_differ_give_no_single_price():
    data = {"@type": "Product", "name": "Lamp", "sku": "L-100", "offers": [{"price": 10}, {"price": 99}]}
    assert notes(distill(data, "<h1>Lamp</h1>")) == ["[page data: sku L-100]"]


def test_items_with_the_same_name_are_told_apart_by_their_link():
    data = item_list(
        {"@type": "Product", "name": "Sofa", "url": "/b", "sku": "BLUE-1"},
        {"@type": "Product", "name": "Sofa", "url": "/a", "sku": "RED-1"},
    )
    text = distill(data, '<ul><li><a href="/a">Sofa</a> red</li><li><a href="/b">Sofa</a> blue</li></ul>')
    assert text.splitlines() == ["Sofa", "[page data: sku RED-1]", "red", "Sofa", "[page data: sku BLUE-1]", "blue"]


def test_an_item_described_twice_gets_one_note():
    item = {"@type": "Product", "name": "Lamp", "url": "/lamp", "sku": "L-100"}
    text = distill([item, item], "<h3>Lamp</h3><footer>Lamp</footer><p>Lamp</p>")
    assert len(notes(text)) == 1


def test_long_descriptions_and_coordinates_only_when_asked_for():
    data = {"@type": "Place", "name": "Old Mill", "description": "A quiet place.", "geo": {"latitude": 51.5}}
    assert notes(distill(data, "<h1>Old Mill</h1>", request="name, city")) == []
    assert notes(distill(data, "<h1>Old Mill</h1>", request="name, description")) == ["[page data: description A quiet place.]"]
    assert notes(distill(data, "<h1>Old Mill</h1>", request="name, latitude")) == ["[page data: latitude 51.5]"]


def test_the_site_itself_is_not_an_item_but_a_listed_company_is():
    company = {"@type": "Organization", "name": "Acme", "foundingDate": "1999-01-01"}
    assert notes(distill(company, "<h3>Acme</h3>")) == []
    assert notes(distill(item_list(company), "<h3>Acme</h3>")) == ["[page data: foundingDate 1999-01-01]"]


def test_the_note_does_not_split_a_link_or_a_markdown_heading():
    data = {"@type": "Product", "name": "Lamp", "sku": "L-100"}
    body = '<h2><a href="/lamp">Lamp</a></h2><p>Nice</p>'
    assert "[Lamp](/lamp) [page data: sku L-100]" in distill(data, body, keep_links=True, markdown=True)


def test_broken_or_odd_data_never_breaks_the_page():
    body = "<h3>Lamp</h3>"
    deep = "[" * 5000 + "]" * 5000
    for data in ("{not json", "", "null", "3", '["a", 1, null]', deep, '{"@type": 5, "name": ["Lamp"]}',
                 '{"@type": "Product", "name": "Lamp", "offers": [null, 3, {}], "url": 7}'):
        assert distill(data, body).startswith("Lamp")


def test_line_breaks_inside_a_script_value_and_html_codes_are_cleaned():
    text = distill('{"@type": "Product", "name": "Salt &amp; Pepper", "material": "<b>Oak</b>\n wood"}',
                   "<h3>Salt &amp; Pepper</h3>")
    assert notes(text) == ["[page data: material Oak wood]"]


def test_trails_and_page_frames_hold_no_items():
    data = {"@graph": [
        {"@type": "BreadcrumbList", "itemListElement": [{"@type": "ListItem", "item": {"@type": "Thing", "name": "Home"}}]},
        {"@type": "CollectionPage", "name": "Lamps", "mainEntity": item_list({"@type": "Product", "name": "Lamp"})},
    ]}
    found = described_items(BeautifulSoup(page(data, ""), "lxml"))
    assert [x["name"] for x in found] == ["Lamp"]
