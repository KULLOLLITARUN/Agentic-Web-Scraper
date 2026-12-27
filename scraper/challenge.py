"""
challenge.py
~~~~~~~~~~~~
Spots a human check (a captcha or "verify you are human" page) in what the
browser saw, so the user hears that instead of "the AI found no data".

Generic on purpose: it looks for the usual wording and captcha widgets, not
for any one site. Many normal pages load a captcha script for their login
form, so the widget markers alone never prove a block; they count only when
the page text is also short.
"""

import re

#: A page with less text than this and a check marker is the check itself.
SHORT_PAGE_CHARS = 1_500

# Words a visible human check uses.
_TEXT_RE = re.compile(
    r"select all (?:the )?(?:images|squares|tiles)\b"
    r"|verify (?:that )?(?:you(?:'re| are)|you(?:’re)) (?:a )?human"
    r"|(?:i(?:'m|’m| am)) not a robot"
    r"|press (?:and|&) hold"
    r"|checking if the site connection is secure"
    r"|unusual traffic from your"
    r"|complete the (?:security )?check",
    re.IGNORECASE,
)

# Captcha widgets and check services in the page's own markup. Turnstile's loader
# script alone is no sign: pages load it for a form, and keep it after a check is passed.
_MARKUP_RE = re.compile(
    r"g-recaptcha|h-captcha|cf-turnstile|challenges\.cloudflare\.com(?!/turnstile/v0/api\.js)|captcha-delivery\.com|px-captcha",
    re.IGNORECASE,
)

HUMAN_CHECK_MESSAGE = (
    "The site showed a human check (a captcha) that Markpull can't pass, so the page's real content "
    "was not readable. Try again later. The optional Camoufox browser sometimes gets past these checks; "
    "Markpull tries it by itself when it is installed."
)

HUMAN_CHECK_HINT = (
    " The page text also mentions a human check, so the site may have hidden its content behind one "
    "that Markpull can't pass. Check the screenshot of what the browser saw."
)


def human_check_in_text(text: str) -> bool:
    """True when the page text contains wording a human check uses."""
    return bool(_TEXT_RE.search(text))


def is_human_check_page(html: str, text: str) -> bool:
    """True when the page is a human check rather than content.

    Wording in the text is enough on a short page; a widget in the markup also
    needs the page to be short, because ordinary pages load captcha scripts.
    """
    if len(text) >= SHORT_PAGE_CHARS:
        return False
    return human_check_in_text(text) or bool(_MARKUP_RE.search(html))
