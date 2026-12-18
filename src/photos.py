"""Free pictures for the 3D pages: Openverse (Flickr/Wikimedia), CC0 / public domain ONLY (no attribution needed, no copyright risk)."""
from __future__ import annotations

import io
import re
import sys
from pathlib import Path

import requests
from PIL import Image

API = "https://api.openverse.org/v1/images/"
HEAD = {"User-Agent": "NewsPages/1.0 (free CC0 picture lookup)"}


def on_topic(r: dict, query: str) -> bool:
    """Every query word is in the title or tags (the search alone happily returns fighter jets for 'ground turkey')."""
    text = (r.get("title") or "").lower() + " " + " ".join(t.get("name", "") for t in r.get("tags") or []).lower()
    return all(w in text for w in query.lower().split())


def pick(results: list[dict], query: str = "") -> dict | None:
    """First usable result (the API already filters license=cc0,pdm): on topic, wide enough, https."""
    for r in results:
        if on_topic(r, query) and r.get("license") in ("cc0", "pdm") and (r.get("width") or 0) >= 500 and str(r.get("url", "")).startswith("https"):
            return {"url": r["url"], "title": (r.get("title") or "")[:80], "license": r["license"], "source": r.get("source", "")}
    return None


COMMONS = "https://commons.wikimedia.org/w/api.php"


def commons(query: str) -> dict | None:
    """Fallback with no key and no tight rate limit: Wikimedia Commons, CC0 / public domain files only."""
    r = requests.get(COMMONS, headers=HEAD, timeout=25, params={
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 20,
        "gsrsearch": f"{query} filetype:bitmap", "prop": "imageinfo", "iiprop": "url|size|extmetadata", "iiurlwidth": 640})
    for pg in (r.json().get("query", {}).get("pages", {})).values():
        ii = (pg.get("imageinfo") or [{}])[0]
        lic = ((ii.get("extmetadata") or {}).get("LicenseShortName") or {}).get("value", "")
        text = pg.get("title", "").lower()
        if re.search(r"logo|icon|flag|coat of arms|map|diagram|chart|screenshot|poster|signature", text):
            continue
        if re.fullmatch(r"(cc0.*|public domain.*|pd[ -].*)", lic.strip(), re.I) and (ii.get("width") or 0) >= 500 \
                and all(w in text for w in query.lower().split()) and str(ii.get("thumburl", "")).startswith("https"):
            return {"url": ii["thumburl"], "title": pg["title"][5:85], "license": "pdm", "source": "wikimedia"}
    return None


def fetch(query: str, out: Path) -> dict | None:
    """Save a <=640 px JPEG for `query` to `out`; returns {title, license, source} or None."""
    try:
        hit = None
        try:
            r = requests.get(API, headers=HEAD, timeout=25, params={
                "q": query, "license": "cc0,pdm", "page_size": 20, "mature": "false", "category": "photograph"})
            hit = pick(r.json().get("results", []), query)
        except Exception as e:
            print(f"photos: openverse {query!r} failed: {str(e)[:80]}", file=sys.stderr)
        hit = hit or commons(query)
        if not hit:
            return None
        im = Image.open(io.BytesIO(requests.get(hit["url"], headers=HEAD, timeout=40).content)).convert("RGB")
        im.thumbnail((640, 640))
        out.parent.mkdir(parents=True, exist_ok=True)
        im.save(out, "JPEG", quality=72)
        return hit
    except Exception as e:
        print(f"photos: {query!r} failed: {str(e)[:100]}", file=sys.stderr)
        return None


def selftest() -> None:
    ok = {"license": "cc0", "width": 900, "url": "https://x/a.jpg", "title": "A"}
    bad = [{"license": "by", "width": 900, "url": "https://x/b.jpg"}, {"license": "cc0", "width": 100, "url": "https://x/c.jpg"}]
    assert pick(bad + [ok])["title"] == "A" and pick(bad) is None
    assert pick([ok], "turkey") is None and pick([dict(ok, tags=[{"name": "Turkey"}])], "turkey")
    print("photos selftest ok")


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        print(fetch(" ".join(sys.argv[1:]), Path("/tmp/photo_test.jpg")))
