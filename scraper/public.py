"""
public.py
~~~~~~~~~
The switch for running Markpull as a public website.

Set ``MARKPULL_PUBLIC=1`` on a server that strangers can reach. Local runs leave
it unset and behave as before. The rules themselves live where they apply
(``api/main.py`` for requests, ``safety.py`` for addresses); this module only
answers "is this a public server?".
"""

import os


def is_public() -> bool:
    """Whether this server is a public website (``MARKPULL_PUBLIC`` set to 1/true/yes)."""
    return os.environ.get("MARKPULL_PUBLIC", "").strip().lower() in ("1", "true", "yes")
