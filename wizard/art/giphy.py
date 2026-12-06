"""Giphy search with the user's own API key (stored in the secrets file)."""

from __future__ import annotations

import json
import re
import urllib.parse
from typing import Callable, Dict, List, Optional

from wizard.plugins.net import FetchError

KEY_NAME = "GIPHY_API_KEY"
_KEY_RE = re.compile(r"^[A-Za-z0-9]{16,64}$")
_PAGE_RE = re.compile(r"^https://(?:www\.)?giphy\.com/(?:gifs|stickers)/(?:[\w-]*-)?([A-Za-z0-9]{6,40})/?(?:\?.*)?$")
_MEDIA_RE = re.compile(r"^https://(?:media\d*|i)\.giphy\.com/")


def valid_key(key: object) -> bool:
    return isinstance(key, str) and bool(_KEY_RE.match(key))


def media_url(url: str) -> str:
    """A giphy.com page link becomes its direct .gif link; other URLs pass through."""
    m = _PAGE_RE.match(url.strip())
    return f"https://i.giphy.com/{m.group(1)}.gif" if m else url.strip()


def search(key: str, q: str, offset: int, fetch: Callable[..., bytes]) -> Dict[str, object]:
    q = q.strip()[:80]
    if not q:
        return {"items": [], "total": 0}
    params = urllib.parse.urlencode({"api_key": key, "q": q, "limit": 24, "offset": max(0, int(offset)),
                                     "rating": "g", "bundle": "messaging_non_clips"})
    try:
        raw = json.loads(fetch("https://api.giphy.com/v1/gifs/search?" + params, accept="application/json"))
    except FetchError as e:
        # Never echo the URL: it contains the key.
        msg = str(e)
        if "403" in msg or "401" in msg or "Forbidden" in msg or "Unauthorized" in msg:
            raise FetchError("Giphy rejected the API key. Check it and try again.") from None
        raise FetchError("Couldn't reach Giphy. Are you offline?") from None
    except ValueError:
        raise FetchError("Giphy sent an unexpected answer.") from None
    items: List[Dict[str, object]] = []
    for g in raw.get("data", []):
        im = g.get("images") or {}
        prev = (im.get("fixed_width_small") or im.get("fixed_width") or {}).get("url")
        full = (im.get("downsized") or im.get("original") or {}).get("url")
        if not (prev and full and _MEDIA_RE.match(prev) and _MEDIA_RE.match(full)):
            continue
        items.append({"id": g.get("id"), "title": (g.get("title") or "")[:120], "preview": prev, "gif": full})
    total = (raw.get("pagination") or {}).get("total_count", len(items))
    return {"items": items, "total": total}
