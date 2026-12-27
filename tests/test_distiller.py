import pytest

from scraper.distiller import LINK_HEADER, TRUNCATION_SUFFIX, Distiller, wanted_attributes


def test_strips_page_chrome_but_keeps_content_headers():
    html = """
    <html><body>
      <header>SITE HEADER</header>
      <nav>menu</nav>
      <main><article><header><h2>Item title</h2></header><p>Item body</p></article></main>
      <footer>footer text</footer>
      <script>var x = 1;</script>
    </body></html>
    """
    text = Distiller().distill(html)

    assert "Item title" in text
    assert "Item body" in text
    for noise in ("SITE HEADER", "menu", "footer text", "var x"):
        assert noise not in text


def test_removes_comments_and_collapses_blank_lines():
    text = Distiller().distill("<p>a</p><!-- hidden --><br><br><br><br><p>b</p>")

    assert "hidden" not in text
    assert "\n\n\n" not in text


def test_short_page_is_not_truncated():
    d = Distiller(max_chars=1000)
    text = d.distill("<p>hello</p>")

    assert text == "hello"
    assert d.truncated is False
    assert d.full_length == 5


def test_long_page_is_truncated_and_flagged():
    d = Distiller(max_chars=1000)
    text = d.distill("<p>" + "x" * 5000 + "</p>")

    assert d.truncated is True
    assert d.full_length == 5000
    assert text == "x" * 1000 + TRUNCATION_SUFFIX


def test_truncation_flag_resets_between_pages():
    d = Distiller(max_chars=1000)
    d.distill("<p>" + "x" * 5000 + "</p>")
    d.distill("<p>short</p>")

    assert d.truncated is False


# ── Data kept from attributes ───────────────────────────────────────────────
BOOK = """
<article class="product_pod">
  <a href="catalogue/a-light_1000/index.html"><img src="media/a.jpg" alt="A Light in the Attic"></a>
  <p class="star-rating Three"><i class="icon-star"></i><i class="icon-star"></i></p>
  <h3><a href="catalogue/a-light_1000/index.html" title="A Light in the Attic">A Light in the ...</a></h3>
  <p class="price_color">£51.77</p>
  <p class="instock availability"><i class="icon-ok"></i> In stock</p>
</article>
"""


def lines(text):
    return [line for line in text.splitlines() if line]


def test_keeps_rating_class_full_title_and_image_alt_by_default():
    text = Distiller().distill(BOOK, "https://books.toscrape.com/")

    assert lines(text) == [
        "[image: A Light in the Attic]",
        "[star-rating Three]",
        "A Light in the Attic",  # the cut link text is replaced by the full title
        "£51.77",
        "In stock",
    ]


def test_links_and_image_urls_only_when_requested():
    text = Distiller().distill(BOOK, "https://books.toscrape.com/", keep_links=True, keep_image_urls=True)

    assert text.startswith(LINK_HEADER.format(url="https://books.toscrape.com/"))
    assert "[image: A Light in the Attic <https://books.toscrape.com/media/a.jpg>] </catalogue/a-light_1000/index.html>" in text
    # Same URL again on the title link: text only.
    assert "\nA Light in the Attic\n" in text + "\n"
    assert text.count("a-light_1000") == 1


def test_link_formats():
    html = """
      <a href="https://other.site/story">Story</a>
      <a href="/item?id=1">12 comments</a>
      <a href="vote?id=1&how=up"><span title="upvote"></span></a>
      <a href="hide?id=1&goto=news">hide</a>
      <a href="/login">login</a>
      <a href="#top">Top</a>
      <a href="javascript:void(0)">Menu</a>
      <a href="/empty"></a>
    """
    text = Distiller().distill(html, "https://news.ycombinator.com/", keep_links=True)

    assert lines(text)[1:] == [
        "Story <https://other.site/story>",
        "12 comments </item?id=1>",
        "[upvote]",
        "hide",
        "login",
        "Top",
        "Menu",
    ]


def test_icon_classes_are_not_exposed():
    text = Distiller().distill('<p class="price"><i class="icon-star"></i>£5</p>')

    assert "icon" not in text


@pytest.mark.parametrize(
    "schema, links, images",
    [
        ("text (string), author (string)", False, False),
        ("title (string), url (string)", True, False),
        ("name (string), profile_link (string)", True, False),
        ("title (string), image (string)", False, True),
        ("company (string), logo_url (string)", True, True),
    ],
)
def test_wanted_attributes_follow_the_requested_fields(schema, links, images):
    assert wanted_attributes(schema) == {"keep_links": links, "keep_image_urls": images}


# ── Markdown output ─────────────────────────────────────────────────────────
def md(html, **kw):
    return Distiller().distill(html, markdown=True, **kw)


def test_text_format_is_unchanged_by_default():
    html = "<p>Price: <b>5</b> USD</p>"

    assert Distiller().distill(html) == "Price:\n5\nUSD"
    assert md(html) == "Price: 5 USD"


def test_markdown_keeps_headings_and_joins_inline_text():
    text = md("<h1>Books</h1><h3>Sub <em>title</em></h3><p>Price: <b>5</b> USD</p>")

    assert text == "# Books\n### Sub title\nPrice: 5 USD"


def test_markdown_lists_are_marked_and_nested_by_indent():
    text = md("<ul><li>One<ul><li>Nested</li></ul></li><li>Two</li></ul><ol><li>First</li><li>Second</li></ol>")

    assert text.splitlines() == ["- One", "  - Nested", "- Two", "1. First", "2. Second"]


def test_markdown_data_table_becomes_rows_with_a_header_rule():
    text = md("<table><thead><tr><th>Name</th><th>Price</th></tr></thead>"
              "<tbody><tr><td>A | B</td><td>$5</td></tr><tr><td>C</td><td>$6</td></tr></tbody></table>")

    assert text.splitlines() == ["| Name | Price |", "|---|---|", "| A \\| B | $5 |", "| C | $6 |"]


def test_markdown_layout_tables_are_flattened_not_turned_into_pipes():
    # Hacker News style: tables for layout, no header cells.
    text = md("<table><tr><td>1.</td><td><a>Story title</a></td></tr><tr><td>120 points</td></tr></table>")

    assert "|" not in text
    assert text.splitlines() == ["1.", "Story title", "120 points"]


def test_markdown_table_with_a_nested_table_is_layout():
    text = md("<table><tr><th>Outer</th></tr><tr><td><table><tr><td>inner</td></tr></table></td></tr></table>")

    assert "|" not in text


def test_markdown_links_use_markdown_syntax_only_when_links_are_wanted():
    html = '<p>Read <a href="/a">the post</a></p>'

    assert md(html, base_url="https://s.test") == "Read the post"
    assert md(html, base_url="https://s.test", keep_links=True).endswith("Read [the post](/a)")


def test_markdown_still_surfaces_attribute_data():
    text = md('<article><h3><a title="A Light in the Attic">A Light in the ...</a></h3>'
              '<p class="star-rating Three"></p><img src="x.jpg" alt="cover"></article>')

    assert "### A Light in the Attic" in text
    assert "A Light in the ..." not in text
    assert "[star-rating Three]" in text
    assert "[image: cover]" in text


def test_markdown_drops_page_chrome_and_keeps_the_title():
    text = md("<html><head><title>My shop</title></head><body><nav>menu</nav><main><p>Item</p></main>"
              "<footer>foot</footer><script>x=1</script></body></html>")

    assert text == "My shop\nItem"


def test_markdown_preformatted_text_keeps_its_lines():
    assert md("<pre>line one\n  line two</pre>").splitlines() == ["line one", "  line two"]


def test_markdown_is_truncated_like_text():
    d = Distiller(max_chars=1000)
    text = d.distill("<p>" + "x" * 5000 + "</p>", markdown=True)

    assert d.truncated and text == "x" * 1000 + TRUNCATION_SUFFIX


def test_link_text_cut_with_unicode_ellipsis_is_replaced_by_the_full_title():
    text = Distiller().distill('<h3><a href="/b" title="Rip it Up and Start Again">Rip it Up and \u2026</a></h3>')

    assert lines(text) == ["Rip it Up and Start Again"]


def test_full_title_is_not_repeated_when_the_link_text_is_not_cut():
    text = Distiller().distill('<a href="/b" title="Tipping the Velvet">Tipping the Velvet</a>')

    assert lines(text) == ["Tipping the Velvet"]


def test_a_label_that_does_not_continue_the_text_is_added_not_swapped_in():
    # "Read more..." is not the start of the title, so both stay: the label is extra information.
    text = Distiller().distill('<a href="/b" title="Quarterly report 2024">Read more...</a>')

    assert lines(text) == ["Read more...", "[Quarterly report 2024]"]


def test_a_link_with_more_than_the_cut_text_keeps_its_other_text():
    html = '<a href="/b" title="A Light in the Attic"><b>New</b> A Light in the ...</a>'

    assert lines(Distiller().distill(html)) == ["New", "A Light in the ...", "[A Light in the Attic]"]


@pytest.mark.parametrize("markdown", [False, True])
def test_a_label_that_is_data_for_programs_is_left_out(markdown):
    code = "ctx_ver=Z39.88-2004&amp;rft_val_fmt=info%3Aofi%2Ffmt&amp;rft.genre=article&amp;rft.date="
    text = Distiller().distill(f'<p>Census 2026<span title="{code}"></span> next</p>', markdown=markdown)

    assert "Census 2026" in text and "next" in text
    assert "ctx_ver" not in text and "[" not in text


@pytest.mark.parametrize("label", [
    "Research & development = growth", "Q&A", "E=mc2", "R&D=yes", "Rating: 4 out of 5", "size=XL", "Tom & Jerry",
])
def test_a_label_in_words_is_kept_even_with_signs_in_it(label):
    assert f"[{label}]" in Distiller().distill(f'<span title="{label.replace("&", "&amp;")}">x</span>')


# ── footers ─────────────────────────────────────────────────────────────────
SITE_FOOTER = '<footer class="site"><p>About us</p></footer>'


@pytest.mark.parametrize("item", ["<li>{}</li>", "<article>{}</article>", '<div class="card">{}</div>'])
def test_the_footer_of_each_item_is_kept_and_the_sites_own_is_not(item):
    cards = "".join(item.format(f"<h3>Plugin {n}</h3><footer class='by'>Author {n}</footer>") for n in (1, 2, 3))
    text = Distiller().distill(f"<main>{cards}</main>{SITE_FOOTER}")

    assert text.splitlines() == ["Plugin 1", "Author 1", "Plugin 2", "Author 2", "Plugin 3", "Author 3"]


def test_lists_and_small_footers_inside_the_sites_footer_go_with_it():
    inner = "<ul>" + "<li><footer>Imprint</footer></li>" * 4 + "</ul>"
    assert Distiller().distill(f"<p>Text</p><footer>{inner}</footer>") == "Text"


def test_a_site_footer_without_a_class_is_not_taken_for_a_cards():
    cards = "".join(f'<div class="card">Card {n}<footer>By {n}</footer></div>' for n in (1, 2, 3))
    text = Distiller().distill(f"<body>{cards}<footer>About us</footer></body>")

    assert text.splitlines() == ["Card 1", "By 1", "Card 2", "By 2", "Card 3", "By 3"]


def test_a_page_with_two_footers_of_its_own_keeps_neither():
    assert Distiller().distill(f"<main><p>Text</p></main>{SITE_FOOTER}{SITE_FOOTER}") == "Text"
