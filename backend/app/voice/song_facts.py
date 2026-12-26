"""What an MC would know about a record: which album it is from.

Streamed songs arrive with a title and an artist only. This asks Apple's public music search (no key)
for the album, and only believes an answer whose artist and title both match. Nothing found, slow or
offline: the DJ just does not mention an album. It must never guess one.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.parse
import urllib.request
from functools import lru_cache

log = logging.getLogger("nqdj.facts")

URL = "https://itunes.apple.com/search"
_COMPILATION = re.compile(
    r"\b(greatest|best of|hits|now that'?s|essentials?|collection|anthology|playlist|karaoke|tribute|various|"
    r"workout|party|mix(?:tape|ed)?|dj mix|top \d+|vol(?:ume)?\.? ?\d+)\b", re.I)
_NOISE = re.compile(r"\s*[\(\[][^)\]]*[\)\]]")


def _key(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _NOISE.sub("", s or "").lower())


def pick_album(results: list[dict], title: str, artist: str) -> str | None:
    """The first real album among search results that is truly this song by this artist."""
    want_t, want_a = _key(title), _key(artist)
    if not want_t or not want_a:
        return None
    for r in results:
        got_a, name = _key(str(r.get("artistName") or "")), str(r.get("collectionName") or "").strip()
        if _key(str(r.get("trackName") or "")) != want_t or not got_a or not (want_a in got_a or got_a in want_a):
            continue
        if not name or re.search(r"- single$", name, re.I) or _COMPILATION.search(name):
            continue
        name = re.sub(r"\s*- EP$", "", _NOISE.sub("", name), flags=re.I).strip()
        if name and _key(name) != want_t:  # a title track: "Iceman, off Iceman" says nothing
            return name[:60]
    return None


@lru_cache(maxsize=256)
def album_of(title: str, artist: str) -> str | None:
    """Album for a song, or None. Blocking (3 s at most): call it off the event loop."""
    if not title or not artist:
        return None
    query = urllib.parse.urlencode({"term": f"{artist} {title}", "entity": "song", "limit": 8})
    try:
        with urllib.request.urlopen(f"{URL}?{query}", timeout=3) as resp:
            return pick_album(json.load(resp).get("results") or [], title, artist)
    except Exception as exc:
        log.info("album lookup skipped: %s", str(exc)[:120])
        return None
