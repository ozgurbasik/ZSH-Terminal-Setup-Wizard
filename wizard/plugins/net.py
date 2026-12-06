"""Small HTTPS fetcher. Uses certifi's CA bundle because python.org builds on
macOS often have no system certificates configured."""

from __future__ import annotations

import ssl
import urllib.request

MAX_BYTES = 5 * 1024 * 1024
USER_AGENT = "zsh-wizard"


class FetchError(Exception):
    pass


def _context() -> ssl.SSLContext:
    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # certifi missing: fall back to the system store
        return ssl.create_default_context()


def fetch(url: str, timeout: float = 15.0, accept: str = "*/*", max_bytes: int = MAX_BYTES) -> bytes:
    if not url.startswith("https://"):
        raise FetchError("only https URLs are fetched")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=_context()) as r:
            data = r.read(max_bytes + 1)
    except Exception as e:  # URLError, HTTPError, timeouts, SSL errors
        raise FetchError(str(getattr(e, "reason", e))) from e
    if len(data) > max_bytes:
        raise FetchError("response too large")
    return data
