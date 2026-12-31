"""Build the static recipe website into ./site (deployed by GitHub Pages).

Affiliate links: add them later in data/affiliate.yaml, e.g.
  "skillet": {name: "Lodge 12-inch cast iron skillet", url: "https://amzn.to/...", note: "the one we use"}
Any recipe tool whose name contains the key gets that link.
"""
from __future__ import annotations

import json
import shutil
from datetime import date, datetime
from xml.sax.saxutils import escape as _escape

import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape

from common import (DATA, POSTED_FILE, ROOT, SITE_OUT, STATE_DIR, board_slug, load_config, load_recipes, log,
                    read_json, recipe_url)
from nutrition import MEAT


def escape(s: str) -> str:
    return _escape(str(s), {'"': "&quot;"})


FEED_ITEMS = 50          # newest pins kept in each board's feed


def write_feeds(cfg: dict, boards: list[dict], write) -> None:
    """Copy published pin images to /pins/ and write one RSS feed per board to
    /feeds/<board-slug>.xml (plus /feeds/all.xml). Pinterest's auto-publish reads them."""
    from email.utils import format_datetime
    pins_src = DATA / "pins"
    if pins_src.exists():
        shutil.copytree(pins_src, SITE_OUT / "pins", dirs_exist_ok=True)
    posted = [p for p in read_json(POSTED_FILE, []) if p.get("via") == "rss" and p.get("image")]
    posted.sort(key=lambda p: p["posted_at"], reverse=True)
    base = cfg["site"]["base_url"]
    site = cfg["site"]

    def item(p) -> str:
        img = f"{base}/{p['image']}"
        f = SITE_OUT / p["image"]
        size = f.stat().st_size if f.exists() else 0
        when = format_datetime(datetime.fromisoformat(p["posted_at"]))
        return (f"<item><title>{escape(p['title'])}</title><link>{escape(p['link'])}</link>"
                f"<guid isPermaLink=\"false\">epk-{escape(p['pin_id'])}</guid><pubDate>{when}</pubDate>"
                f"<description><![CDATA[<img src=\"{img}\" alt=\"{escape(p.get('alt_text', ''))}\"/><p>"
                f"{escape(p.get('description', ''))}</p>]]></description>"
                f"<enclosure url=\"{img}\" type=\"image/jpeg\" length=\"{size}\"/>"
                f"<media:content url=\"{img}\" medium=\"image\" type=\"image/jpeg\"/></item>")

    def feed(path: str, title: str, link: str, desc: str, items: list[dict]) -> None:
        body = "".join(item(p) for p in items[:FEED_ITEMS])
        write(path, '<?xml version="1.0" encoding="UTF-8"?>\n'
              '<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/" '
              'xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
              f"<title>{escape(title)}</title><link>{escape(link)}</link>"
              f"<description>{escape(desc)}</description><language>{site['language']}</language>"
              f'<atom:link href="{base}/{path}" rel="self" type="application/rss+xml"/>'
              f"{body}</channel></rss>\n")

    for b in boards:
        mine = [p for p in posted if p["board"] == b["name"]]
        feed(f"feeds/{b['slug']}.xml", f"{site['name']}: {b['name']}", f"{base}/c/{b['slug']}/",
             b["description"], mine)
    feed("feeds/all.xml", site["name"], f"{base}/", site["tagline"], posted)


def asset_version() -> str:
    """Cache-busting tag: changes whenever the CSS/JS change."""
    import hashlib
    h = hashlib.sha1()
    for f in sorted((ROOT / "assets").glob("site.*")):
        h.update(f.read_bytes())
    return h.hexdigest()[:8]


def ingredient_line(i: dict) -> str:
    parts = [str(i.get("qty", "")).strip(), str(i.get("unit", "")).strip(), str(i.get("item", "")).strip()]
    s = " ".join(p for p in parts if p)
    if i.get("note"):
        s += f", {i['note']}"
    return s


def jsonld(cfg: dict, r: dict, url: str) -> str:
    return json.dumps({
        "@context": "https://schema.org",
        "@type": "Recipe",
        "name": r["title"],
        "description": r["description"],
        "image": [p["web"] for p in r["photos"][:3]],
        "author": {"@type": "Organization", "name": cfg["site"]["author"]},
        "datePublished": r.get("created", date.today().isoformat()),
        "prepTime": f"PT{r['prep_minutes']}M",
        "cookTime": f"PT{r['cook_minutes']}M",
        "totalTime": f"PT{r['total_minutes']}M",
        "recipeYield": f"{r['servings']} servings",
        "recipeCategory": r.get("category", ""),
        "recipeCuisine": r.get("cuisine", ""),
        "keywords": ", ".join(r.get("keywords", [])),
        "recipeIngredient": [ingredient_line(i) for i in r["ingredients"]],
        "recipeInstructions": [{"@type": "HowToStep", "text": s} for s in r["steps"]],
        "url": url,
        **({"nutrition": {"@type": "NutritionInformation", "proteinContent": f"{r['protein_g']} g",
                          "servingSize": "1 serving"}} if r.get("protein_g") else {}),
    }, ensure_ascii=False).replace("</", "<\\/")


def tools_for(r: dict, aff: dict) -> list[dict]:
    out = []
    for t in r.get("tools", []):
        hit = next((v for k, v in aff.items() if k.lower() in t.lower()), None)
        out.append({"name": hit.get("name", t), "url": hit.get("url"), "note": hit.get("note")} if hit else {"name": t})
    return out


PRIVACY = """
<p>Last updated: {date}</p>
<p>{name} ("we") runs this website and the {name} Pinterest account. This policy explains what data we handle.</p>
<h2>Website visitors</h2>
<p>This is a static website hosted on GitHub Pages. We do not use accounts, forms or cookies.
GitHub may log basic technical data (such as IP address) for security; see GitHub's privacy statement.</p>
<p>We count visits with GoatCounter, a privacy-friendly counter that sets no cookies and stores no personal
data (no IP addresses). It tells us which pages and which of our Pinterest pins bring visitors, so we can make
more of the recipes people like. See goatcounter.com/privacy.</p>
<h2>Pinterest integration</h2>
<p>Our own automation uses the Pinterest API only to publish pins and boards to <strong>our own</strong> Pinterest
account and to read analytics for those pins. We do not access, collect, store or share any data about other
Pinterest users. Access tokens are stored as encrypted secrets and used only for this purpose.</p>
<h2>Affiliate links</h2>
<p>Some recipe pages contain affiliate links. If you buy through them, the retailer may set its own cookies under its own policy.</p>
<h2>Contact</h2>
<p>Questions: open an issue on this site's GitHub repository.</p>
"""

ABOUT = """
<p>{name} shares easy, reliable recipes for busy home cooks: {tagline}</p>
<p>Every recipe is checked against established, published recipes for the same dish before it goes live:
ingredient ratios, temperatures, timings and food-safety temperatures. Photos are real food photography from
Unsplash and show the style of the dish.</p>
"""


def main() -> None:
    cfg = load_config()
    site = dict(cfg["site"])
    recipes = sorted(load_recipes(), key=lambda r: r.get("created", ""), reverse=True)
    aff_file = DATA / "affiliate.yaml"
    aff = yaml.safe_load(aff_file.read_text()) if aff_file.exists() else {}
    aff = aff or {}

    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(["html"]))
    veg_boards = {b["name"] for b in cfg["boards"] if b.get("vegetarian")}
    for r in recipes:                          # fields the cards/filters need
        items_txt = " ".join(str(i.get("item", "")) for i in r.get("ingredients", []))
        r["veg"] = r["board"] in veg_boards or not MEAT.search(items_txt)
        r["search_text"] = " ".join([r["title"], r["board"], " ".join(r.get("keywords", [])), items_txt]).lower()
    boards = []
    for b in cfg["boards"]:
        first = next((r for r in recipes if r["board"] == b["name"] and r.get("photos")), None)
        boards.append({"name": b["name"], "slug": board_slug(b["name"]), "description": b["description"],
                       "image": first["photos"][0]["web"] if first else None})
    featured = sorted([r for r in recipes if r.get("photos")], key=lambda r: -(r.get("protein_g") or 0))[:3]
    if len(featured) == 3:                 # middle card is the front one: put the top recipe there
        featured = [featured[1], featured[0], featured[2]]
    product = cfg.get("product") if (cfg.get("product") or {}).get("url") else None
    common = {"site": site, "boards": boards, "year": date.today().year, "product": product,
              "asset_v": asset_version()}

    if SITE_OUT.exists():
        shutil.rmtree(SITE_OUT)
    SITE_OUT.mkdir(parents=True)
    shutil.copytree(ROOT / "assets", SITE_OUT / "assets")
    urls = []

    def write(rel: str, html: str):
        p = SITE_OUT / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(html, encoding="utf-8")

    tpl3d = (ROOT / "templates" / "news3d.html").read_text(encoding="utf-8")       # 3D news pages (src/news.py)
    for q in read_json(STATE_DIR / "news_queue.json", []):
        if q.get("page"):
            data = json.dumps(q["page"], ensure_ascii=False).replace("</", "<\\/")
            write(f"n/{q['id']}/index.html", tpl3d.replace("__DATA__", data)
                  .replace("__TITLE__", _escape(q["page"]["headline"])))
            for img in (ROOT / "data" / "news").glob(f"{q['id']}-*.jpg"):        # CC0/PD part pictures (src/photos.py)
                shutil.copy(img, SITE_OUT / "n" / q["id"] / f"p{img.stem.rsplit('-', 1)[1]}.jpg")

    import recipe3d                                                              # 3D recipe pages for video pins (n/r-<slug>/)
    for r in recipes:
        pg = recipe3d.page(r, recipe_url(cfg, r), (r.get("created") or "")[:10] or "2026")
        write(f"n/r-{r['slug']}/index.html", tpl3d.replace("__DATA__", json.dumps(pg, ensure_ascii=False).replace("</", "<\\/"))
              .replace("__TITLE__", _escape(pg["headline"])))

    base = site["base_url"]
    for r in recipes:
        url = recipe_url(cfg, r)
        related = [x for x in recipes if x["board"] == r["board"] and x["slug"] != r["slug"]][:4]
        html = env.get_template("recipe.html").render(
            **common, r=r, url=url, hero=r["photos"][0], gallery=r["photos"][1:4],
            tools=tools_for(r, aff), related=related, board_slug=board_slug(r["board"]),
            jsonld=jsonld(cfg, r, url))
        write(f"recipes/{r['slug']}/index.html", html)
        urls.append((url, r.get("created")))

    for b in boards:
        items = [r for r in recipes if r["board"] == b["name"]]
        url = f"{base}/c/{b['slug']}/"
        write(f"c/{b['slug']}/index.html", env.get_template("list.html").render(
            **common, heading=b["name"], intro=b["description"], items=items, url=url))
        urls.append((url, None))

    import charts                                          # topic + chart pages the list pins link to
    import roundups
    extra = [(kw, f"All our {kw.lower()} with exact amounts and protein per serving.", words) for kw, words in roundups.TOPICS]
    for heading, intro, words, slug in [(h, i, w, board_slug(h)) for h, i, w in extra] + [
            (c["title"], f"{c['text']}: {charts.line(c)}. Values: USDA FoodData Central.", c["words"], c["slug"]) for c in charts.CHARTS]:
        items = roundups.topic_recipes(recipes, words)
        if items:
            url = f"{base}/c/{slug}/"
            write(f"c/{slug}/index.html", env.get_template("list.html").render(
                **common, heading=heading, intro=intro, items=items, url=url))
            urls.append((url, None))

    write("index.html", env.get_template("home.html").render(
        **common, items=recipes, featured=featured, url=f"{base}/"))
    urls.append((f"{base}/", None))
    today = date.today().isoformat()
    for rel, heading, text in (("privacy", "Privacy policy", PRIVACY), ("about", "About", ABOUT)):
        write(f"{rel}/index.html", env.get_template("page.html").render(
            **common, heading=heading, url=f"{base}/{rel}/",
            content=text.format(date=today, name=site["name"], tagline=site["tagline"])))
        urls.append((f"{base}/{rel}/", None))

    sm = ['<?xml version="1.0" encoding="UTF-8"?>',
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for u, d in urls:
        sm.append(f"<url><loc>{escape(u)}</loc>" + (f"<lastmod>{d}</lastmod>" if d else "") + "</url>")
    sm.append("</urlset>")
    write("sitemap.xml", "\n".join(sm))
    write("robots.txt", f"User-agent: *\nAllow: /\nSitemap: {base}/sitemap.xml\n")
    write_feeds(cfg, boards, write)
    write(".nojekyll", "")
    if site.get("custom_domain"):
        write("CNAME", site["custom_domain"].strip() + "\n")
    log(f"site built: {len(recipes)} recipes, {len(urls)} pages -> {SITE_OUT}")


if __name__ == "__main__":
    main()
