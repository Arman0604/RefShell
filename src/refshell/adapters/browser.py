"""Validate without network access. Launch only on an explicit open request."""

import webbrowser
from urllib.parse import urlsplit

from pydantic import HttpUrl, ValidationError

from refshell.core.models import Link, RefError


def link(value: str) -> Link:
    try:
        parts = urlsplit(value)
        if (
            parts.scheme in {"http", "https"}
            and parts.hostname
            and parts.username is None
            and "\\" not in value
            and "%" not in parts.netloc
            and all(c.isprintable() and not c.isspace() for c in value)
        ):
            HttpUrl(value)
            return Link(url=value)
    except (ValueError, ValidationError):
        pass
    raise RefError("invalid_url", "Use a valid HTTP(S) URL without embedded credentials.")


def open_url(item: Link) -> None:
    try:
        if webbrowser.open(link(item.url).url):
            return
    except (webbrowser.Error, OSError):
        pass
    raise RefError("browser_unavailable", "No browser accepted the request.", 4)
