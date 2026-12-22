"""
public.py
~~~~~~~~~
The switch for running Markpull as a public website.

Set ``MARKPULL_PUBLIC=1`` on a server that strangers can reach. Local runs leave
it unset and behave as before. The rules themselves live where they apply
(``api/main.py`` for requests, ``safety.py`` for addresses); this module only
answers "is this a public server?", and reads the on/off settings.
"""

import os


def env_flag(name: str) -> bool:
    """Whether an environment setting is on (``1``, ``true`` or ``yes``)."""
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes")


def is_public() -> bool:
    """Whether this server is a public website (``MARKPULL_PUBLIC`` set to 1/true/yes)."""
    return env_flag("MARKPULL_PUBLIC")
