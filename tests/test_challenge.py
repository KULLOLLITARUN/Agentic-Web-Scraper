from scraper.challenge import human_check_in_text, is_human_check_page

LONG_TEXT = "Some real page text. " * 200  # well past the short-page limit


def test_wording_of_a_check_is_found():
    assert human_check_in_text("Select all images with motorcycles")
    assert human_check_in_text("Please verify you are human to continue")
    assert human_check_in_text("I'm not a robot")
    assert human_check_in_text("Press and hold the button")
    assert not human_check_in_text("Ten motorcycles for sale, select a model")


def test_a_short_page_with_check_wording_is_a_check():
    assert is_human_check_page("<p>x</p>", "Verify you are human\nSelect all images with buses")


def test_a_short_page_with_a_captcha_widget_is_a_check():
    html = '<div class="g-recaptcha" data-sitekey="k"></div>'
    assert is_human_check_page(html, "Please wait")


def test_a_long_page_is_never_called_a_check():
    # Ordinary pages load a captcha script for their login form.
    html = '<script src="https://www.google.com/recaptcha/api.js"></script><div class="g-recaptcha"></div>'
    assert not is_human_check_page(html, LONG_TEXT + " verify you are human")


def test_a_short_plain_page_is_not_a_check():
    assert not is_human_check_page("<p>Item one</p>", "Item one\nItem two")
