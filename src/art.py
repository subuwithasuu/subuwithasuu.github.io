"""Explainer illustration per part: Gemini draws a small SVG cross-section/diagram; we keep only safe drawing tags.
The page animates it (lines draw on, shapes fade in, labels pop) while the caption is read. Nothing here is fetched
from the web, so there is no copyright; a part with no usable drawing keeps its 3D shape."""
from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET

from common import log

TAGS = {"g", "path", "circle", "ellipse", "rect", "line", "polyline", "polygon", "text"}
ATTRS = {"d", "cx", "cy", "r", "rx", "ry", "x", "y", "x1", "y1", "x2", "y2", "width", "height", "points", "fill",
         "stroke", "stroke-width", "opacity", "fill-opacity", "stroke-opacity", "transform", "text-anchor",
         "font-size", "font-weight", "stroke-linecap", "stroke-linejoin", "stroke-dasharray"}
COLOR = re.compile(r"^(none|currentColor|#[0-9a-fA-F]{3,8}|[a-z]{3,20})$")
NUM = re.compile(r"^[0-9a-zA-Z .,\-+()%]*$")


def sanitize(svg: str, allowed_words: set[str], max_len: int = 3200) -> str:
    """Return safe inner markup or ''. Text labels must reuse words of the part's own name/detail (no invented claims)."""
    if not isinstance(svg, str) or not 40 < len(svg) <= max_len:
        return ""
    try:
        root = ET.fromstring(f'<svg xmlns:x="x">{svg}</svg>')
    except ET.ParseError:
        return ""
    out, shapes, texts = [], 0, 0

    def walk(el) -> str:
        """Keep what is safe, drop the rest (a whole-drawing reject threw away almost every Gemini answer)."""
        nonlocal shapes, texts
        tag = el.tag.split("}")[-1]
        if tag not in TAGS:
            return ""
        attrs = []
        for k, v in el.attrib.items():
            k = k.split("}")[-1]
            if k not in ATTRS or len(v) > 400:
                continue
            if k in ("fill", "stroke"):
                attrs.append(f'{k}="{v if COLOR.match(v) else "currentColor"}"')
            elif NUM.match(v):
                attrs.append(f'{k}="{v}"')
        if tag == "text":
            txt = (el.text or "").strip()[:18]
            ws = re.findall(r"[a-z]+", txt.lower())
            if not txt or re.search(r"\d", txt) or any(w not in allowed_words for w in ws) or len(el) or texts >= 4:
                return ""
            texts += 1
            return f"<text {' '.join(attrs)}>{txt.replace('&', '&amp;').replace('<', '&lt;')}</text>"
        inner = "".join(walk(c) for c in el)
        if tag != "g":
            shapes += 1
        return f"<{tag} {' '.join(attrs)}>{inner}</{tag}>"

    for c in root:
        out.append(walk(c))
    return "".join(out) if 4 <= shapes <= 60 else ""


def prompt(parts: list[dict], field: str) -> str:
    items = "\n".join(f'{i}. {p["name"]}: {p["detail"]}' for i, p in enumerate(parts))
    return (
        f"Draw one small explanatory diagram for each numbered part of a {field} explainer, like a clean magnified "
        "cross-section from a science documentary. Return JSON {\"art\": [svg0, svg1, ...]} with one string per part. "
        "Each string is SVG INNER markup only (no <svg> wrapper), coordinates in a 1000x560 box, centred. "
        "Style: thin glowing line art. Use stroke=\"currentColor\" for main outlines (stroke-width 3-5, fill=\"none\"), "
        "soft filled shapes with fill=\"currentColor\" and fill-opacity 0.12-0.35, a few small circles for particles, "
        "arrows as paths. 8-30 shapes. Show the idea physically (layers, flows, a cell, a chip, a grid, a molecule, "
        "a before/after) so a viewer understands it without sound. Add 1-3 <text> callout labels "
        "(font-size 30, text-anchor=\"middle\", fill=\"#ffffff\") of at most 3 words, using ONLY words that appear in "
        "that part's name or sentence. No numbers, no <defs>, no gradients, no images, no scripts, no style attributes. "
        f"Each string under 3000 characters.\nPARTS:\n{items}")


def draw(gem, parts: list[dict], field: str) -> None:
    """Add sanitized part['art'] in place (missing/unsafe drawings are simply left out)."""
    try:
        res = gem.generate_json(prompt(parts, field), temperature=0.6)
    except Exception:
        return
    arts = res.get("art") if isinstance(res, dict) else None
    for p, svg in zip(parts, arts if isinstance(arts, list) else []):
        words = set(re.findall(r"[a-z]+", (p["name"] + " " + p["detail"]).lower()))
        good = sanitize(svg, words)
        if good:
            p["art"] = good
        else:
            log(f"art: dropped drawing for {p['name']!r} ({len(svg) if isinstance(svg, str) else type(svg).__name__} chars)")


if __name__ == "__main__":
    ok = ('<g stroke="currentColor" fill="none" stroke-width="4"><circle cx="500" cy="280" r="120"/>'
          '<path d="M 300 280 L 700 280"/><rect x="380" y="200" width="240" height="160" rx="20"/>'
          '<circle cx="450" cy="250" r="10" fill="currentColor"/></g>'
          '<text x="500" y="500" font-size="30" text-anchor="middle" fill="#ffffff">Cell skin</text>')
    w = {"cell", "skin", "mole"}
    assert sanitize(ok, w) and "<text" in sanitize(ok, w)
    assert "42" not in sanitize(ok.replace("Cell skin", "Cell 42 skin"), w)      # invented label word/number dropped
    assert "script" not in sanitize(ok + '<script>x()</script>', w)
    assert "url(" not in sanitize(ok.replace('stroke="currentColor"', 'stroke="url(#a)"', 1), w)
    assert "onclick" not in sanitize(ok.replace("<g ", '<g onclick="x()" ', 1), w)
    assert sanitize("<g><circle cx='1' cy='1' r='1'/></g>", w) == ""              # too little drawing
    print("art selftest ok" if "--selftest" in sys.argv else "art ok")
