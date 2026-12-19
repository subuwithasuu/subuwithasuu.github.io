"""Daily news research -> infographic posts for X (and LinkedIn text). Runs in the GitHub workflow news.yml.

Pipeline: fetch free RSS/API sources (finance, deep tech/AI, medicine/science; mostly international)
-> Gemini picks the best 2 stories (or a plain score if there is no Gemini) -> read the article ->
Gemini writes the infographic facts -> EVERY number is checked against the article text
-> Pillow draws a 1080x1350 PNG -> queue entry in data/state/news_queue.json.
The Mac job (scripts/mac_social.py) posts the queue to X. No Gemini: facts are the article's own sentences.
Finance and medical graphics carry a "not advice" line. No buy/sell advice, no hype words, ever.
"""
from __future__ import annotations

import html
import re
import time
import sys
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

import requests
from PIL import Image, ImageDraw

from common import DATA, STATE_DIR, load_config, log, now_utc, read_json, write_json
from hooks import BANNED
import art
import photos
from make_pin import font

QUEUE = STATE_DIR / "news_queue.json"
SEEN = STATE_DIR / "news_seen.json"
IMG_DIR = DATA / "news"
UA = {"User-Agent": "Mozilla/5.0 (compatible; ResearchDigest/1.0)"}
MAX_AGE_H = 48
SKIP = re.compile(r"STAT\+|pharmalittle|the download|newsletter|podcast|week in|roundup|live updates", re.I)
# obscure method papers: acronym-colon titles, "learning to X", "towards/beyond ..."; minor fund/listing filler
NICHE = re.compile(r"^[A-Za-z0-9\-]{2,14}: |\blearning to\b|\b(towards?|beyond)\b|\bbenchmark for\b|fund assets|^(how|why) ", re.I)
JUNK = re.compile(r"browser|cookie|subscribe|javascript|sign in|newsletter|closing date|all rights reserved", re.I)
ADVICE = re.compile(r"\b(buy|sell|short|you should|will (soar|crash|surge|plunge|skyrocket)|"
                    r"cures?|guaranteed|can'?t lose|to the moon)\b", re.I)

# name, url, field, weight (primary data / research > general news)
SOURCES = [
    ("BBC Business", "https://feeds.bbci.co.uk/news/business/rss.xml", "FINANCE", 1.0),
    ("CNBC", "https://www.cnbc.com/id/10000664/device/rss/rss.html", "FINANCE", 0.9),
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml", "FINANCE", 1.2),
    ("ECB", "https://www.ecb.europa.eu/rss/press.html", "FINANCE", 1.3),
    ("SCMP", "https://www.scmp.com/rss/92/feed", "FINANCE", 1.0),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml", "FINANCE", 0.7),
    ("MIT Technology Review", "https://www.technologyreview.com/feed/", "TECH", 1.2),
    ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index", "TECH", 1.0),
    ("IEEE Spectrum", "https://spectrum.ieee.org/feeds/feed.rss", "TECH", 1.2),
    ("Quanta Magazine", "https://api.quantamagazine.org/feed/", "SCIENCE", 1.3),
    ("Nature", "https://www.nature.com/nature.rss", "SCIENCE", 1.5),
    ("Hacker News", "hn", "TECH", 1.0),
    ("Hugging Face Papers", "hf", "TECH", 1.0),
    ("OpenAI", "https://openai.com/news/rss.xml", "TECH", 1.5),
    ("Google DeepMind", "https://deepmind.google/blog/rss.xml", "TECH", 1.5),
    ("Hugging Face Blog", "https://huggingface.co/blog/feed.xml", "TECH", 1.3),
    ("Yahoo Finance", "https://finance.yahoo.com/news/rssindex", "FINANCE", 0.9),
    ("MarketWatch", "http://feeds.marketwatch.com/marketwatch/topstories/", "FINANCE", 0.9),
    ("Fierce Biotech", "https://www.fiercebiotech.com/rss/xml", "MEDICAL", 1.3),
    ("Medical Xpress", "https://medicalxpress.com/rss-feed/", "MEDICAL", 1.0),
    ("STAT", "https://www.statnews.com/feed/", "MEDICAL", 1.2),
    ("WHO", "https://www.who.int/rss-feeds/news-english.xml", "MEDICAL", 1.3),
    ("Nature Medicine", "https://www.nature.com/nm.rss", "MEDICAL", 1.5),
    ("ScienceDaily Health", "https://www.sciencedaily.com/rss/top/health.xml", "MEDICAL", 1.0),
    ("BBC Health", "https://feeds.bbci.co.uk/news/health/rss.xml", "MEDICAL", 1.0),
    ("BBC Science", "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml", "SCIENCE", 1.0),
]
ACCENT = {"FINANCE": "#34D399", "TECH": "#60A5FA", "MEDICAL": "#F472B6", "SCIENCE": "#FBBF24"}
DISCLAIMER = {"FINANCE": "For information only. Not financial advice.",
              "MEDICAL": "General information only. Not medical advice."}


# ------------------------------------------------------------------ fetching
def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def _when(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parse_feed(xml: bytes, name: str, field: str, weight: float) -> list[dict]:
    out = []
    for it in ET.fromstring(xml).iter():
        if it.tag.rsplit("}", 1)[-1] not in ("item", "entry"):
            continue
        d: dict = {}
        for c in it:
            t = c.tag.rsplit("}", 1)[-1]
            if t == "link":
                d.setdefault("link", c.get("href") or (c.text or "").strip())
            else:
                d.setdefault(t, c.text or "")
        when = _when(d.get("pubDate") or d.get("published") or d.get("updated") or d.get("date"))
        title = _clean(d.get("title"))
        if when and title and d.get("link"):
            out.append({"title": title, "link": d["link"], "when": when, "source": name, "field": field,
                        "weight": weight, "summary": _clean(d.get("description") or d.get("summary")
                                                            or d.get("encoded") or d.get("content"))[:1500]})
    return out


def _fetch(src) -> list[dict]:
    name, url, field, weight = src
    try:
        if url == "hf":
            r = requests.get("https://huggingface.co/api/daily_papers", headers=UA, timeout=20)
            r.raise_for_status()
            return [{"title": p["paper"]["title"], "link": f"https://huggingface.co/papers/{p['paper']['id']}",
                     "when": _when(p["paper"].get("publishedAt")) or now_utc(), "source": name, "field": field,
                     "weight": weight + min(p["paper"].get("upvotes", 0), 100) / 100,
                     "summary": _clean(p["paper"].get("summary"))[:1500]} for p in r.json() if p["paper"].get("upvotes", 0) >= 60 and not NICHE.search(p["paper"]["title"])]
        if url == "hn":                          # front page with real vote counts = what the crowd finds interesting
            r = requests.get("https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=60", headers=UA, timeout=20)
            r.raise_for_status()
            return [{"title": h["title"], "link": h["url"], "when": datetime.fromtimestamp(h["created_at_i"], timezone.utc),
                     "source": name, "field": field, "weight": weight + min(h.get("points", 0), 600) / 1200,
                     "summary": f"{h['title']} ({h.get('points', 0)} points, {h.get('num_comments', 0)} comments on Hacker News)",
                     "rich": True} for h in r.json()["hits"] if h.get("url") and h.get("points", 0) >= 80]
        r = requests.get(url, headers=UA, timeout=20)
        r.raise_for_status()
        return parse_feed(r.content, name, field, weight)
    except Exception as e:                       # one dead feed must not stop the day
        log(f"news: {name} skipped ({str(e)[:80]})")
        return []


def gather(max_age_h: int = MAX_AGE_H) -> list[dict]:
    with ThreadPoolExecutor(8) as ex:
        items = [i for lst in ex.map(_fetch, SOURCES) for i in lst]
    seen = read_json(SEEN, {})
    now = now_utc()
    fresh = [i for i in items if i["link"] not in seen and now - i["when"] <= timedelta(hours=max_age_h)
             and (len(i["summary"]) >= 80 or i.get("rich")) and not SKIP.search(i["title"]) and not (i["source"] in ("Hugging Face Papers", "SCMP") and NICHE.search(i["title"]))]
    words = [{w for w in re.findall(r"[a-z0-9]{5,}", i["title"].lower())} for i in fresh]
    for k, i in enumerate(fresh):                # score: source quality + crowd votes, newer first, +buzz when other outlets cover it
        buzz = sum(1 for j, o in enumerate(fresh) if o["source"] != i["source"] and len(words[k] & words[j]) >= 3)
        i["score"] = (i["weight"] + 0.3 * min(buzz, 3)) * (1 - (now - i["when"]).total_seconds() / 3600 / (max_age_h * 1.5))
    fresh.sort(key=lambda i: -i["score"])
    log(f"news: {len(items)} items, {len(fresh)} fresh and new")
    return fresh


def page_text(item: dict) -> str:
    """Title + summary + the article's own paragraphs (the only facts a post may use)."""
    text = f"{item['title']}. {item['summary']}"
    try:
        r = requests.get(item["link"], headers=UA, timeout=20)
        paras = [_clean(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", r.text, re.S | re.I)]
        text += " " + " ".join(p for p in paras if len(p) > 60 and not JUNK.search(p))[:7000]
    except Exception:
        pass
    return text


# ------------------------------------------------------------------ choosing and writing
def pick(gem, cands: list[dict], n: int, per_field: int = 12) -> list[dict]:
    pool = [i for f in ACCENT for i in [c for c in cands if c['field'] == f][:per_field]]     # top of every field, not just the loudest
    fallback = []
    for i in pool:                               # plain choice: best story of each field first
        if i["field"] not in [f["field"] for f in fallback]:
            fallback.append(i)
    fallback = (fallback + [i for i in pool if i not in fallback])[:n]
    if not gem:
        return fallback
    lines = "\n".join(f"{k}. [{i['field']}] {i['source']} | {i['title']} | {i['summary'][:200]}"
                      for k, i in enumerate(pool))
    try:
        r = gem.generate_json(
            f"Pick the {n} best stories for readers who love finance, deep tech/AI research and medical "
            "science, worldwide (most readers are outside the US). PRIORITY: new AI model releases and "
            "benchmark comparisons, research papers and advances in biotech/medicine/health, deep tech, "
            "finance companies, results and market returns.\nGOOD: a real new finding, dataset, "
            "result, launch or decision with concrete numbers; genuinely good news; research papers.\n"
            "BAD: politics, crime, celebrity, opinion, how-to, ads, rumours, US-only local stories, a company's paper or post about its own product, job ads, paywalled teasers.\n"
            "QUALITY BAR: pick a story only if a smart non-expert would stop scrolling for it. Research papers only when the headline result is "
            "understandable in one sentence AND matters (a major lab or model, a big benchmark jump, a real medical or science finding). "
            "REJECT obscure niche arXiv papers (acronym-only titles, narrow method tweaks, 'learning to X efficiently'). Prefer a named company, "
            "model, drug, central bank or country with a number over a method abstract.\n"
            f"Use different fields. Stories:\n{lines}\n\nReturn JSON: {{\"picks\": [story numbers]}}",
            temperature=0.2)
        ids = [int(x) for x in r["picks"]][:n]
        chosen = [pool[k] for k in dict.fromkeys(ids) if 0 <= k < len(pool)]
        return chosen if len(chosen) == n else (chosen + [f for f in fallback if f not in chosen])[:n]
    except Exception as e:
        log(f"news: pick fallback ({str(e)[:80]})")
        return fallback


def _nums(s: str) -> list[str]:
    return [m.rstrip(".,").replace(",", "") for m in re.findall(r"\d[\d,]*\.?\d*", s)]


def check(story: dict, source: str, field: str, min_facts: int = 3) -> list[str]:
    """Errors (empty = ok). Numbers must appear in the article; no hype, no advice, sizes fit."""
    errs = []
    need = ("headline", "facts", "x_text", "li_text")
    if not all(story.get(k) for k in need) or not isinstance(story["facts"], list):
        return ["missing fields"]
    facts = [str(f) for f in story["facts"]]
    stat = story.get("stat") or {}
    text = " ".join([story["headline"], *facts, story.get("why", ""), story["x_text"], story["li_text"],
                     str(stat.get("value", "")), str(stat.get("label", ""))])
    src = source.replace(",", "")
    for n in set(_nums(text)):
        if n not in src and not (len(n) == 4 and 2019 <= int(n[:4] or 0) <= 2030):
            errs.append(f"number {n} not in article")
    if BANNED.search(text) or ADVICE.search(text):
        errs.append("hype or advice wording")
    if not min_facts <= len(facts) <= 4 or any(len(f) > 110 for f in facts):
        errs.append(f"need {min_facts}-4 facts of at most 110 chars")
    if len(story["headline"]) > 85 or len(story.get("why", "")) > 130 or len(story["x_text"]) > 235:
        errs.append("too long")
    parts = story.get("parts") or []
    if parts and (not isinstance(parts, list) or not 3 <= len(parts) <= 5 or any(
            not isinstance(q, dict) or not q.get("name") or len(str(q.get("name"))) > 22 or len(str(q.get("detail", ""))) > 140
            for q in parts)):
        errs.append("parts: 3-5 items, name<=22, detail<=140")
    text += " " + " ".join(str(q.get("detail", "")) for q in parts if isinstance(q, dict))
    for n in set(_nums(text)):
        if n not in src and not (len(n) == 4 and 2019 <= int(n[:4] or 0) <= 2030) and f"number {n} not in article" not in errs:
            errs.append(f"number {n} not in article")
    if stat and (len(str(stat.get("value", ""))) > 9 or len(str(stat.get("label", ""))) > 60):
        errs.append("stat too long")
    return errs


def fallback_story(item: dict, source: str) -> dict | None:
    """No AI: the feed's own summary sentences (so every number is real), one or two facts."""
    sents = [x.strip() for x in re.split(r"(?<=[.!?])\s+", item["summary"]) if 25 <= len(x) <= 110]
    if len(sents) < 2:
        return None
    cut = lambda t, n: t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"
    return {"headline": cut(item["title"], 85), "stat": None, "facts": sents[:3], "why": "",
            "x_text": cut(item["title"] + ". " + sents[0], 230), "li_text": f"{item['title']}\n\n" + "\n".join("• " + x for x in sents[:3])}


def write(gem, item: dict, source: str) -> dict | None:
    if gem:
        prompt = (f"Write an infographic post from ONLY this article text. Field: {item['field']}.\n"
                  f"SOURCE: {item['source']}\nARTICLE:\n{source[:6500]}\n\n"
                  "Return JSON: {\"headline\": plain-language headline <=85 chars, \"stat\": {\"value\": "
                  "the ONE most striking number with unit e.g. \"42%\" or \"$3.1B\" (<=9 chars), \"label\": "
                  "what it measures <=60 chars} or null, \"facts\": 3 short facts (<=110 chars each) that "
                  "each add something new, \"why\": why it matters in <=130 chars, \"x_text\": a post for X "
                  "<=235 chars (no link, no hashtags, no emoji), \"li_text\": a LinkedIn post of 400-700 "
                  "chars: a first line that makes a smart reader stop, 3 short bullet lines starting with "
                  "'•', one why-it-matters line, then 3 hashtags, \"kind\": \"injection\" if the story is about a "
                  "drug, injection, vaccine or medicine, otherwise \"stack\", \"maker\": the company or lab behind it "
                  "(<=30 chars), \"parts\": 3-5 components that take the subject apart, front to back (what is new, "
                  "how it works, the key mechanism or number, what it was tested on), each {\"name\": <=22 chars, "
                  "\"detail\": one sentence <=140 chars from the article, \"photo\": 1-2 English words naming a concrete "
                  "physical thing a stock photo could show for this part (e.g. syringe, microchip, laboratory, tomato), "
                  "or \"\" if none}}.\n"
                  "RULES: every number and claim must be in the article. State what was found and who "
                  "found it. No hype, no predictions, no investment advice, no 'cure' claims; say 'in a "
                  "study' or 'the company said' when that is what the article says. Neutral, precise tone.")
        for _ in range(2):
            try:
                s = gem.generate_json(prompt, temperature=0.3)
                errs = check(s, source, item["field"])
                if not errs:
                    return s
                log(f"news: rewrite {item['title'][:40]!r}: {errs[:2]}")
                prompt += f"\nYour last answer was rejected: {errs}. Fix exactly that."
            except Exception as e:
                log(f"news: gemini failed ({str(e)[:80]})")
                break
    s = fallback_story(item, source)
    return s if s and not check(s, source, item["field"], 1) else None


# ------------------------------------------------------------------ infographic
W, H = 1080, 1350


def _wrap(d, text, f, width, maxlines):
    lines, cur = [], ""
    for w in text.split():
        t = f"{cur} {w}".strip()
        if d.textlength(t, font=f) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines[:maxlines] if len(lines) <= maxlines else lines[:maxlines - 1] + [lines[maxlines - 1] + "…"]


def render(story: dict, item: dict, path) -> None:
    acc = ACCENT[item["field"]]
    for k in (1.0, 0.92, 0.85, 0.78):            # shrink until everything fits above the footer
        im = Image.new("RGB", (W, H), "#0E1624")
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, W, 10], fill=acc)
        y = 56
        label = item["field"]
        f = font("caps", 28)
        w = d.textlength(label, font=f) + 48
        d.rounded_rectangle([64, y, 64 + w, y + 52], 26, fill=acc)
        d.text((88, y + 8), label, font=f, fill="#0E1624")
        day = item["when"].strftime("%-d %b %Y")
        d.text((W - 64, y + 8), day, font=font("body", 28), fill="#8A97AB", anchor="ra")
        y += 100
        hf = font("caps", int(68 * k))
        for ln in _wrap(d, story["headline"], hf, W - 128, 4):
            d.text((64, y), ln, font=hf, fill="#FFFFFF")
            y += int(80 * k)
        y += 24
        stat = story.get("stat")
        if stat and stat.get("value"):
            d.text((64, y - 10), str(stat["value"]), font=font("impact", int(170 * k)), fill=acc)
            y += int(180 * k)
            lf = font("body", int(34 * k))
            for ln in _wrap(d, str(stat["label"]), lf, W - 128, 2):
                d.text((64, y), ln, font=lf, fill="#C5CEDB")
                y += int(44 * k)
            y += 28
        ff = font("body", int(36 * k))
        for n, fact in enumerate(story["facts"], 1):
            lines = _wrap(d, fact, ff, W - 128 - 110, 3)
            hh = max(int(len(lines) * 46 * k) + 40, 96)
            d.rounded_rectangle([64, y, W - 64, y + hh], 22, fill="#172338")
            d.ellipse([88, y + hh // 2 - 28, 144, y + hh // 2 + 28], fill=acc)
            d.text((116, y + hh // 2), str(n), font=font("caps", 32), fill="#0E1624", anchor="mm")
            for j, ln in enumerate(lines):
                d.text((176, y + 20 + int(j * 46 * k)), ln, font=ff, fill="#E8EDF5")
            y += hh + 18
        if story.get("why"):
            y += 10
            d.text((64, y), "WHY IT MATTERS", font=font("caps", 26), fill=acc)
            y += 42
            wf = font("body", int(36 * k))
            for ln in _wrap(d, story["why"], wf, W - 128, 3):
                d.text((64, y), ln, font=wf, fill="#FFFFFF")
                y += int(46 * k)
        if y <= H - 150:
            break
    d.line([64, H - 118, W - 64, H - 118], fill="#26344B", width=2)
    host = urlparse(item["link"]).netloc.replace("www.", "")
    d.text((64, H - 100), f"Source: {item['source']}  ·  {host}", font=font("body", 27), fill="#8A97AB")
    if item["field"] in DISCLAIMER:
        d.text((64, H - 56), DISCLAIMER[item["field"]], font=font("body", 24), fill="#66738A")
    im.save(path, optimize=True)


# ------------------------------------------------------------------ main
def run(per_day: int | None = None, gem=None, bank_days: int = 0) -> list[dict]:
    """Daily: today's `per_day` fresh stories. bank_days>0: a bank of per_day*bank_days stories for the
    coming days (older news allowed, 5 days), flagged bank=True, each with its planned day."""
    cfg = load_config()
    per_day = per_day or cfg.get("news", {}).get("per_day", 2)
    today = f"{now_utc():%F}"
    queue = read_json(QUEUE, [])
    if not bank_days and any(q["day"] == today and not q.get("bank") for q in queue):
        log("news: today already done")
        return []
    total = per_day * bank_days if bank_days else per_day
    cands = gather(120 if bank_days else MAX_AGE_H)
    made, tried = [], set()
    t_end = time.time() + 40 * 60                # stop in time to save what is done
    first = now_utc().date() + timedelta(days=1)
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    while len(made) < total and time.time() < t_end and len(tried) < total * 2 + 12:
        pool = [c for c in cands if c["link"] not in tried]
        recent = {m["field"] for m in made[-3:]} if bank_days else {m["field"] for m in made}
        pool = [c for c in pool if c["field"] not in recent] or pool          # rotate fields
        chosen = pick(gem, pool, min(6 if bank_days else per_day, total - len(made)), 20 if bank_days else 12)
        if not chosen:
            break
        for item in chosen:
            tried.add(item["link"])
            if len(made) >= total or time.time() > t_end:
                break
            story = write(gem, item, page_text(item))
            if not story:
                log(f"news: skipped {item['title'][:50]!r} (no checked story)")
                continue
            k = len(made)
            day = f"{first + timedelta(days=k // per_day):%F}" if bank_days else today
            qid = f"n-{day}-{k % per_day + 1}"
            taken = {q["id"] for q in queue} | {m["id"] for m in made}
            while qid in taken:                  # never overwrite a banked/scheduled story (its page is already linked)
                qid += "x"
            render(story, item, IMG_DIR / f"{qid}.png")
            if gem and story.get("parts"):
                art.draw(gem, story["parts"], item["field"])             # explainer diagram per part (src/art.py)
            for j, part in enumerate(story.get("parts") or []):       # free CC0/PD picture per part (src/photos.py); none = shape
                q = str(part.pop("photo", "") or "")[:24].strip()
                if q and photos.fetch(q, IMG_DIR / f"{qid}-{j}.jpg"):
                    part["img"] = f"p{j}.jpg"
            made.append({"id": qid, "day": day, "field": item["field"], "headline": story["headline"],
                         "x_text": story["x_text"], "li_text": story["li_text"], "link": item["link"],
                         "source": item["source"], "image": f"data/news/{qid}.png", "status": "ready",
                         "bank": bool(bank_days), "score": round(item["score"], 2),
                         "page": {"field": item["field"], "accent": ACCENT[item["field"]], "headline": story["headline"],
                                  "stat": story.get("stat"), "facts": story["facts"], "why": story.get("why", ""),
                                  "kind": story.get("kind") if story.get("kind") in ("injection", "stack") else "stack",
                                  "maker": str(story.get("maker") or "")[:30], "parts": story.get("parts") or [],
                                  "source": item["source"], "link": item["link"],
                                  "date": item["when"].strftime("%-d %b %Y"),
                                  "disclaimer": DISCLAIMER.get(item["field"], "")}})
            log(f"news: {qid} [{item['field']}] {story['headline']}")
    seen = read_json(SEEN, {})
    seen.update({m["link"]: today for m in made})
    cutoff = f"{now_utc() - timedelta(days=30):%F}"
    write_json(SEEN, {k: v for k, v in seen.items() if v >= cutoff})
    keep = [q for q in queue if q["day"] >= f"{now_utc() - timedelta(days=21):%F}" and q["id"] not in {m["id"] for m in made}] + made
    write_json(QUEUE, keep)
    for f in IMG_DIR.glob("*.jpg"):
        if f.stem.rsplit("-", 1)[0] not in {q["id"] for q in keep}:
            f.unlink()
    for f in IMG_DIR.glob("*.png"):              # drop pictures nothing refers to any more
        if f"data/news/{f.name}" not in {q["image"] for q in keep}:
            f.unlink()
    return made


if __name__ == "__main__":
    gem = None
    try:
        from gemini import Gemini
        gem = Gemini(load_config())
    except Exception as e:
        log(f"news: no Gemini ({str(e)[:60]}), plain choice")
    if "--backfill-art" in sys.argv:             # draw diagrams for stories made before src/art.py existed
        queue = read_json(QUEUE, [])
        for q in queue:
            pts = (q.get("page") or {}).get("parts") or []
            if gem and pts and not any(x.get("art") for x in pts) and q["status"] in ("ready", "scheduled", "planned"):
                art.draw(gem, pts, q["field"])
        write_json(QUEUE, queue)
        sys.exit(0)
    bank = int(sys.argv[sys.argv.index("--bank") + 1]) if "--bank" in sys.argv else 0
    out = run(gem=gem, bank_days=bank)
    sys.exit(0 if out or any(q["day"] == f"{now_utc():%F}" for q in read_json(QUEUE, [])) else 1)
