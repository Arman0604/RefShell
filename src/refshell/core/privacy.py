"""Best-effort masking for bounded, explicitly requested command output."""

import re

_AUTH = re.compile(r"(?i)(\b(?:authorization|proxy-authorization)\s*:\s*)[^\r\n]+")
_BEARER = re.compile(r"(?i)(\bbearer[ \t]+)[^\s,;]+")
_COOKIE = re.compile(r"(?im)^([ \t]*(?:set-)?cookie[ \t]*:[ \t]*)[^\r\n]+")
_TOKEN = re.compile(
    r"""(?ix)(["']?[\w.-]{0,64}(?:password|passwd|secret|token|api[_-]?key|access[_-]?key|cookie)"""
    r"""["']?\s*[:=]\s*)(?:"[^"\n]*"|'[^'\n]*'|[^\s,;]+)"""
)
_URL = re.compile(r"(?i)([a-z][a-z0-9+.-]{0,24}://)[^/\s@]+@")
_KEYS = re.compile(r"\b(?:sk-[\w-]{12,}|gsk_[\w-]{12,}|gh[pousr]_[\w-]{12,}|AKIA[A-Z0-9]{16})\b")


# Strip terminal commands before masking credentials or interpreting diagnostic lines.
_ESCAPE = re.compile(
    r"(?:\x1b\[|\x9b)[0-?]*[ -/]*[@-~]"
    r"|(?:\x1b[\]PX^_]|[\x90\x98\x9d-\x9f])[^\x07\x1b\r\n\x9c]*(?:\x07|\x1b\\|\x9c)?"
    r"|\x1b[ -/]*[@-~]"
)


def clean_output(text: str) -> str:
    return "".join(c for c in _ESCAPE.sub("", text) if c.isprintable() or c in "\r\n\t")


def has_key_or_url_credentials(text: str) -> bool:
    """Check key signatures and embedded URL credentials without copying file content."""
    return bool(_KEYS.search(text) or ("://" in text and _URL.search(text)))


def redact(text: str) -> str:
    text = _AUTH.sub(r"\1[redacted]", text)
    text = _BEARER.sub(r"\1[redacted]", text)
    text = _COOKIE.sub(r"\1[redacted]", text)
    text = _TOKEN.sub(r"\1[redacted]", text)
    text = _URL.sub(r"\1[redacted]@", text)
    return _KEYS.sub("[redacted]", text)
