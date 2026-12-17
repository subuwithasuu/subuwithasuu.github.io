"""Roundup pins: "6 High Protein Breakfast Ideas (25g+ Protein Each)".

Why: searching Pinterest for our keywords (Dec 2026) shows the top results are
almost all roundups - a big number, a grid of 4-12 dish photos, "30g+ protein".
Single-recipe pins barely show up. So each day rss_publish adds `per_day`
roundup pins on top of the normal queue. Each roundup:
  * targets one real Pinterest search keyword (Pinterest Trends, US, top monthly)
  * shows 6 (or 4) of our recipes from the matching board, rotated daily
  * links to that board's page on the site (all the recipes, one click each)
The learning loop sees them as layout="roundup", so it can compare them with
single pins once there is click data.
"""
from __future__ import annotations

import random
import re
from datetime import datetime

from common import DATA, STATE_DIR, board_slug, log, read_json, write_json

CHECKS_FILE = STATE_DIR / "photo_checks.json"   # {photo_id: true/false} - Gemini looked once


def get_gem(cfg: dict):
    """Gemini for photo checks, or None (no key / no quota) -> photos used unchecked."""
    import os
    if not os.environ.get("GEMINI_API_KEY"):
        return None
    try:
        from gemini import Gemini
        return Gemini(cfg)
    except Exception as e:
        log(f"photo check: no Gemini ({e}); photos unchecked")
        return None


def good_photos(gem, recipe: dict, cache: dict, need: int = 1) -> list[dict]:
    """Up to `need` of the recipe's photos that Gemini confirms show this dish (verdicts cached
    in photo_checks.json, so each photo is looked at once). gem None / check error: unchecked."""
    import pexels
    out = []
    for ph in recipe["photos"][:4]:
        if len(out) >= need:
            break
        key = str(ph["id"])
        if key not in cache:
            if gem is None:
                out.append(ph)
                continue
            try:
                img = pexels.download(ph, width=512).read_bytes()
                ans = gem.generate_json(
                    f'Is this photo clearly the finished dish "{recipe["title"]}" (or a very close '
                    'version of it), appetizing, with the food as the main subject? Strict: a raw '
                    'ingredient, a different dish, product packaging or brand logos, or a scene where '
                    'the food is small is false. Reply JSON {"match": true|false, '
                    '"has_text_logo_or_packaging": true|false}.',
                    image=img, temperature=0.0)
                cache[key] = bool(ans.get("match")) and ans.get("has_text_logo_or_packaging") is False
            except Exception as e:
                log(f"photo check failed ({str(e)[:80]}); using photo unchecked")
                out.append(ph)
                continue
        if cache[key]:
            out.append(ph)
    return out


# keyword (pin headline) -> boards to pull recipes from. First board = feed it goes to.
KEYWORDS = [
    ("High Protein Breakfast Ideas", ["High Protein Breakfast"]),
    ("High Protein Dinner Ideas", ["High Protein Dinners", "High Protein Chicken Recipes"]),
    ("High Protein Meal Prep Recipes", ["High Protein Meal Prep"]),
    ("High Protein Snacks", ["High Protein Snacks"]),
    ("Cheap High Protein Meal Prep", ["Budget High Protein Meals"]),
    ("30 Minute High Protein Meals", ["30 Minute High Protein Meals"]),
    ("High Protein Chicken Recipes", ["High Protein Chicken Recipes"]),
    ("High Protein Vegetarian Meals", ["High Protein Vegetarian"]),
    ("High Protein Lunch Ideas", ["High Protein Meal Prep", "30 Minute High Protein Meals"]),
    ("Easy High Protein Meals", ["High Protein Dinners", "30 Minute High Protein Meals",
                                 "Budget High Protein Meals"]),
]
LIGHT = [0, 4, 2]             # config palettes with light backgrounds: they get more saves
DAY_PLAN_EVERY = 4            # every 4th roundup is a 'full day of eating' plan
DAY_MEALS = [("Breakfast", ["High Protein Breakfast"]),
             ("Lunch", ["High Protein Meal Prep", "30 Minute High Protein Meals"]),
             ("Snack", ["High Protein Snacks"]),
             ("Dinner", ["High Protein Dinners", "High Protein Chicken Recipes"])]
SLOT_HOURS = [13, 16, 19, 22]  # UTC: 4 a day across the US day (was 2)


def short_name(title: str) -> str:
    """'High-Protein Crispy Peanut Tofu Stir-Fry (35g Protein)' -> 'Crispy Peanut Tofu Stir-Fry'."""
    t = re.split(r"\s[|(:–-]\s|\(", title)[0]
    t = re.sub(r"(?i)\b(high[- ]protein|protein[- ]packed|\d+g\s*protein|\d+[- ]minute|easy|quick|healthy)\b", "", t)
    t = re.sub(r"\s+", " ", t).strip(" -,")
    return t or title


def due(posted: list[dict], now: datetime) -> bool:
    today = now.date().isoformat()
    n_today = sum(1 for p in posted if p.get("layout") == "roundup" and p["posted_at"][:10] == today)
    return n_today < sum(1 for h in SLOT_HOURS if now.hour >= h)


def make(cfg: dict, recipes: list[dict], posted: list[dict], now: datetime,
         cache: dict | None = None) -> dict | None:
    """Render one roundup into data/pins and return its posted.json entry (or None)."""
    import make_pin
    import pexels
    gem = get_gem(cfg)
    cache = read_json(CHECKS_FILE, {}) if cache is None else cache   # share the caller's dict
    used_kw = [p.get("hook_type_kw") for p in posted if p.get("layout") == "roundup"]
    # Pinterest Trends weekly change per keyword (Mac helper); rising searches go first among equals
    hot = {t["kw"]: t.get("weekly") or 0 for t in read_json(STATE_DIR / "search_trends.json", {}).get("pinterest", [])}
    order = sorted(range(len(KEYWORDS)), key=lambda i: (used_kw.count(KEYWORDS[i][0]),
                                                       -hot.get(KEYWORDS[i][0].lower(), 0),
                                                       -max([j for j, k in enumerate(used_kw) if k == KEYWORDS[i][0]] or [-1])))
    rng = random.Random(now.strftime("%Y%m%d%H"))
    if len(used_kw) % DAY_PLAN_EVERY == DAY_PLAN_EVERY - 1:
        plan = day_plan(cfg, gem, cache, recipes, posted, now, rng, len(used_kw))
        if plan:
            return plan
    for i in order:
        kw, boards = KEYWORDS[i]
        pool = [r for r in recipes if r["board"] in boards and r.get("photos") and r.get("protein_g")]
        if len(pool) < 4:
            continue
        rng.shuffle(pool)
        items = []
        for r in pool:                                   # walk the shuffled pool until 6 good photos
            if len(items) >= 8:                          # top protein pins show 6-12 dishes
                break
            ok = good_photos(gem, r, cache, need=1)
            if not ok:
                continue
            ph = ok[0]
            try:
                items.append((short_name(r["title"]), r["protein_g"], pexels.download(ph, width=800)))
            except Exception as e:                       # a photo hiccup: skip that recipe
                log(f"roundup: photo failed for {r['slug']}: {e}")
        write_json(CHECKS_FILE, cache)
        if len(items) < 4:
            continue
        items = items[:8] if len(items) >= 8 else items[:6] if len(items) >= 6 else items[:4]
        n, minp = len(items), min(g for _, g, _ in items)
        floor = max(10, minp // 5 * 5)
        guid = f"roundup-{now:%Y%m%d-%H}"
        out = DATA / "pins" / f"{guid}.jpg"
        make_pin.render_roundup(cfg, f"{n} {kw}", f"{floor}g+ protein each  •  easy recipes",
                                items, out, palette=LIGHT[len(used_kw) % len(LIGHT)])
        names = ", ".join(nm for nm, _, _ in items)
        slug = board_slug(boards[0])
        log(f"ROUNDUP {guid}: {n} {kw}")
        return {
            "pin_id": guid, "via": "rss", "slot": guid, "slug": f"c/{slug}", "kind": "image",
            "variant": 0, "board": boards[0],
            "title": f"{n} {kw} ({floor}g+ Protein Each)"[:100],
            "description": (f"{n} easy {kw.lower()} with {floor}g+ protein per serving: {names}. "
                            f"Real recipes with exact amounts and protein per serving. Save this pin for "
                            f"your next meal plan.")[:500],
            "alt_text": f"Collage of {n} high-protein dishes: {names}"[:500],
            "link": f"{cfg['site']['base_url']}/c/{slug}/?pin={guid}", "image": f"pins/{guid}.jpg",
            "posted_at": now.isoformat(), "hook_type": "roundup", "hook_type_kw": kw,
            "layout": "roundup", "palette": LIGHT[len(used_kw) % len(LIGHT)], "protein_g": floor,
        }
    log("roundup: not enough recipes with photos yet")
    return None


def day_plan(cfg, gem, cache, recipes, posted, now, rng, k) -> dict | None:
    """'Full Day of Eating: 150g Protein' pin: one recipe per meal, protein summed (trending format)."""
    import make_pin
    import pexels
    recent = {p.get("slug") for p in posted[-60:]}
    items, picked = [], []
    for meal, boards in DAY_MEALS:
        pool = [r for r in recipes if r["board"] in boards and r.get("photos") and r.get("protein_g")]
        rng.shuffle(pool)
        pool.sort(key=lambda r: r["slug"] in recent)      # fresh recipes first
        for r in pool:
            ok = good_photos(gem, r, cache, need=1)
            if not ok:
                continue
            try:
                items.append((f"{meal}: {short_name(r['title'])}", r["protein_g"], pexels.download(ok[0], width=800)))
            except Exception as e:
                log(f"day plan: photo failed for {r['slug']}: {e}")
                continue
            picked.append(r)
            break
    write_json(CHECKS_FILE, cache)
    if len(items) < len(DAY_MEALS):
        log("day plan: missing a meal, doing a normal roundup")
        return None
    total = sum(g for _, g, _ in items)
    guid = f"roundup-{now:%Y%m%d-%H}"
    out = DATA / "pins" / f"{guid}.jpg"
    pal = LIGHT[k % len(LIGHT)]
    make_pin.render_roundup(cfg, f"Full Day of Eating: {total}g Protein",
                            "4 easy meals  •  no protein shakes", items, out, palette=pal)
    names = ", ".join(short_name(r["title"]) for r in picked)
    slug = board_slug("High Protein Meal Prep")
    log(f"DAY PLAN {guid}: {total}g")
    return {
        "pin_id": guid, "via": "rss", "slot": guid, "slug": f"c/{slug}", "kind": "image",
        "variant": 0, "board": "High Protein Meal Prep",
        "title": f"High Protein Meal Plan: Full Day of Eating ({total}g Protein)"[:100],
        "description": (f"A full day of high protein eating with {total}g protein from real food: {names}. "
                        f"Easy recipes with exact amounts. Save this meal plan for next week.")[:500],
        "alt_text": f"High protein meal plan collage: {names}"[:500],
        "link": f"{cfg['site']['base_url']}/c/{slug}/?pin={guid}", "image": f"pins/{guid}.jpg",
        "posted_at": now.isoformat(), "hook_type": "roundup", "hook_type_kw": "Full Day of Eating",
        "layout": "roundup", "palette": pal, "protein_g": total,
    }
