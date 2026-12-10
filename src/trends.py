"""Weekly trend scan: what high-protein food is rising right now?

Once every 7 days (on the first recipe run after that), Gemini searches the web
(Google Search grounding, free tier) for food and protein trends that are rising
this month: dishes, ingredients, formats. Results go to data/state/trends.json and
are fed into the recipe idea prompt, so roughly a third of new recipes ride a
current trend. Trend recipes still pass the same fact-check, protein check and
validator as every other recipe, so they stay real dishes with real quantities.
If the search quota is used up, the previous week's trends are kept.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from common import STATE_DIR, log, now_utc, read_json, write_json

TRENDS_FILE = STATE_DIR / "trends.json"
SEARCH_FILE = STATE_DIR / "search_trends.json"     # Mac helper: Pinterest + Google Trends exports, weekly

# US food moments. Pinterest users plan ~45 days ahead, so a moment is "on" from 45 days
# before until its date. shortcut: dates are fixed through Apr 2027 (end of the plan); add more to extend.
MOMENTS = [
    ("2026-12-25", "Christmas", "high-protein Christmas breakfast/brunch, holiday party snacks, lighter holiday mains"),
    ("2026-12-31", "New Year's Eve", "high-protein party appetizers and snacks"),
    ("2027-01-20", "New Year resolutions / January reset", "healthy high-protein meal prep, low calorie high protein, weight loss friendly dinners"),
    ("2027-02-07", "Super Bowl", "high-protein game day snacks, wings, dips, chili"),
    ("2027-02-14", "Valentine's Day", "high-protein desserts, date night dinners, chocolate protein treats"),
    ("2027-03-12", "Lent (meatless Fridays)", "high-protein fish and vegetarian dinners"),
    ("2027-03-17", "St Patrick's Day", "high-protein green smoothies, Irish-inspired dishes"),
    ("2027-03-28", "Easter", "high-protein Easter brunch, egg dishes, spring salads"),
    ("2027-05-09", "Mother's Day", "high-protein brunch"),
    ("2027-05-31", "Memorial Day", "high-protein grilling, BBQ chicken, summer salads"),
]


def upcoming_moments(today=None, ahead_days: int = 45) -> list[tuple[str, str, str]]:
    today = today or now_utc().date()
    return [m for m in MOMENTS if 0 <= (datetime.fromisoformat(m[0]).date() - today).days <= ahead_days]


def search_lines() -> str:
    """Real search data (Pinterest Trends + Google Trends, via the Mac helper) for prompts."""
    st = read_json(SEARCH_FILE, {})
    pins = sorted(st.get("pinterest", []), key=lambda t: -(t.get("weekly") or 0))[:15]
    rising = (st.get("google") or {}).get("rising", [])[:12]
    out = []
    if pins:
        out.append("Pinterest searches (US, 'protein', top monthly; weekly change): " +
                   "; ".join(f"{t['kw']} ({t['weekly']:+d}%)" for t in pins if t.get("weekly") is not None))
    if rising:
        out.append("Google searches rising this month (US): " + "; ".join(f"{q} ({c})" for q, c in rising))
    return "\n".join(out)
NEWS_QUERIES = ["high protein recipe trend", "high protein food trend", "viral recipe tiktok",
                "pinterest food trends", "protein snack trend", "cottage cheese recipe viral"]
MAX_AGE = timedelta(days=7)


def current() -> list[dict]:
    return read_json(TRENDS_FILE, {}).get("trends", [])


def headlines(days: int = 30) -> list[str]:
    """Recent food-trend headlines from Google News search RSS (free, works from GitHub)."""
    import re as _re
    import requests
    from urllib.parse import quote
    out: list[str] = []
    for q in NEWS_QUERIES:
        url = (f"https://news.google.com/rss/search?q={quote(q)}+when:{days}d"
               "&hl=en-US&gl=US&ceid=US:en")
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
            titles = _re.findall(r"<item>.*?<title>(.*?)</title>", r.text, _re.S)[:15]
            out += [_re.sub(r"<!\[CDATA\[|\]\]>", "", t).strip() for t in titles]
        except Exception as e:
            log(f"trends: news fetch failed for '{q}': {e}")
    seen, uniq = set(), []
    for t in out:
        if t.lower() not in seen:
            seen.add(t.lower())
            uniq.append(t)
    return uniq[:80]


def refresh(gem, cfg: dict, force: bool = False) -> list[dict]:
    old = read_json(TRENDS_FILE, {})
    if not force and old.get("updated") and now_utc() - datetime.fromisoformat(old["updated"]) < MAX_AGE:
        return old.get("trends", [])
    boards = [b["name"] for b in cfg["boards"]]
    today = now_utc().date()
    prompt = f"""Today is {today.isoformat()}. Search the web for HIGH-PROTEIN food and recipe trends that are
rising right now (the last 4-6 weeks): on Pinterest (Pinterest Trends / Pinterest Predicts), TikTok and
Instagram food creators, Google search interest, food media and grocery news. Think of specific dishes,
ingredients (e.g. a protein ingredient getting popular), formats (e.g. bowls, bakes, sheet pans) and
seasonal/holiday moments coming up in the next 4 weeks.

REAL SEARCH DATA (use it: these are what people are searching right now):
{search_lines() or "(none this week)"}
FOOD MOMENTS COMING UP (Pinterest users plan ~45 days ahead; include one trend for each):
{chr(10).join(f"- {d}: {name}: {idea}" for d, name, idea in upcoming_moments()) or "(none)"}

Keep only trends that fit this niche: {cfg['niche']['description']}.
Skip supplements brands, diets with medical claims, and anything unsafe.

Reply with ONLY a JSON array inside a ```json code block, 5-8 items:
[{{"trend": "short name", "why_now": "one line with the evidence",
   "dish_ideas": ["2-3 concrete, real, cookable dishes riding this trend"],
   "boards": ["which of these boards it fits: {', '.join(boards)}"],
   "source": "one URL"}}]"""
    def clean(res):
        return [t for t in (res or []) if isinstance(t, dict) and t.get("trend") and t.get("dish_ideas")][:8]

    trends, source = [], "web search"
    try:
        trends = clean(gem.generate_json(prompt, grounded=True, json_mode=False, temperature=0.3))
    except Exception as e:
        log(f"trend scan: web search unavailable ({str(e)[:120]}); using news headlines")
    if not trends:
        # Free-tier search grounding is often used up: read this month's real headlines
        # instead and let Gemini pick out only the trends those headlines show.
        news = headlines()
        if news:
            source = "news headlines"
            news_prompt = prompt.replace(
                "Search the web for", "Using ONLY these real headlines from the last 30 days, identify") + \
                "\n\nHEADLINES:\n" + "\n".join(f"- {h}" for h in news) + \
                "\nOnly report trends these headlines actually support; put the matching headline in \"source\"."
            try:
                trends = clean(gem.generate_json(news_prompt, temperature=0.3))
            except Exception as e:
                log(f"trend scan failed ({str(e)[:120]}); keeping previous trends")
    if not trends:
        return old.get("trends", [])
    write_json(TRENDS_FILE, {"updated": now_utc().isoformat(), "source": source, "trends": trends})
    log("trends: " + "; ".join(t["trend"] for t in trends))
    return trends


def prompt_block(board: dict) -> str:
    """Lines for the idea prompt: trends that fit this board (or all, if none match)."""
    trends = current()
    fit = [t for t in trends if board["name"] in t.get("boards", [])] or trends
    moments = upcoming_moments()
    if not fit and not moments:
        return ""
    lines = "\n".join(f"- {t['trend']}: {', '.join(t['dish_ideas'][:3])}" for t in fit[:5])
    mlines = "\n".join(f"- {name} ({d}): {idea}" for d, name, idea in moments)
    return f"""
RISING RIGHT NOW (from this week's trend scan). Make about one third of your ideas ride one of these
trends when it genuinely fits this board, still as a real, proven dish:
{lines}
{"SEASONAL MOMENTS (people search for these now): make one idea fit one of them when it suits this board:" + chr(10) + mlines if mlines else ""}
"""


if __name__ == "__main__":
    from common import load_config
    from gemini import Gemini
    cfg = load_config()
    print(json.dumps(refresh(Gemini(cfg), cfg, force=True), indent=1, ensure_ascii=False))
