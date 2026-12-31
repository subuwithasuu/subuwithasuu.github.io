"""Protein cheat-sheet pins ("30g of Protein: 9 Easy Foods").

Why (31 Dec 2026): the pins Pinterest itself recommends to this account are food charts, and we made none.
Numbers: USDA FoodData Central (SR Legacy). Every row carries its proof (grams of food, protein per 100 g,
kcal per 100 g) and tests/run_tests.py recalculates what the pin says.
Photos: data/charts_photos.json, one hand-checked photo per food.

  python src/charts.py    # fetch photo candidates for foods without a photo (needs UNSPLASH_ACCESS_KEY)
"""
from __future__ import annotations

from common import DATA, log, read_json, write_json

PHOTOS_FILE = DATA / "charts_photos.json"        # {food key: photo record}
CANDIDATES_FILE = DATA / "charts_candidates.json"

# food key: (photo search, word the photo description must contain)
FOODS = {
    "chicken": ("grilled chicken breast sliced", "chicken"), "turkey": ("roasted turkey breast slices", "turkey"),
    "beef": ("cooked ground beef", "beef"), "shrimp": ("cooked shrimp plate", "shrimp"),
    "salmon": ("cooked salmon fillet plate", "salmon"), "eggs": ("boiled eggs halves", "egg"),
    "cottage": ("cottage cheese bowl", "cottage"), "yogurt": ("plain greek yogurt bowl", "yogurt"),
    "tempeh": ("tempeh", "tempeh"), "cod": ("cooked white fish fillet", "fish"), "whites": ("egg whites", "egg"),
}

# rows: (food name, what the tile says, food key, grams of food, protein/100 g, kcal/100 g)
CHARTS = [
    {"slug": "30g-protein-foods", "title": "30g of Protein: 9 Easy Foods", "head": "What 30g of Protein Looks Like",
     "sub": "pick one per meal", "board": "High Protein Dinners", "kind": "portion", "words": r"chicken|beef|salmon|shrimp|turkey",
     "text": "How much food gives you about 30g of protein",
     "rows": [("Chicken breast, cooked", "3.5 oz", "chicken", 99, 31.0, 165), ("Turkey breast, cooked", "3.5 oz", "turkey", 99, 30.1, 147),
              ("Lean ground beef, cooked", "4 oz", "beef", 113, 25.6, 182), ("Shrimp, cooked", "4.5 oz", "shrimp", 128, 24.0, 99),
              ("Salmon, cooked", "5 oz", "salmon", 142, 22.1, 206), ("Large eggs", "5 eggs", "eggs", 250, 12.6, 155),
              ("Cottage cheese, 2%", "1¼ cups", "cottage", 283, 10.4, 81), ("Greek yogurt, nonfat", "1¼ cups", "yogurt", 306, 9.53, 54),
              ("Tempeh", "5.3 oz", "tempeh", 150, 20.3, 192)]},
    {"slug": "high-protein-low-calorie-foods", "title": "High Protein Low Calorie Foods: Grams per 100 Calories",
     "head": "High Protein Low Calorie Foods", "sub": "protein per 100 calories", "board": "High Protein Meal Prep",
     "kind": "per100kcal", "words": r"shrimp|chicken|turkey|cottage|yogurt|egg white",
     "text": "Protein you get from 100 calories of each food",
     "rows": [("Shrimp", "24g", "shrimp", None, 24.0, 99), ("Cod", "21g", "cod", None, 22.8, 105), ("Egg whites", "20g", "whites", None, 10.9, 52),
              ("Turkey breast", "20g", "turkey", None, 30.1, 147), ("Chicken breast", "18g", "chicken", None, 31.0, 165),
              ("Greek yogurt, nonfat", "17g", "yogurt", None, 9.53, 54), ("Cottage cheese, 1%", "17g", "cottage", None, 12.4, 72),
              ("Lean ground beef", "14g", "beef", None, 25.6, 182), ("Salmon", "10g", "salmon", None, 22.1, 206)]},
]


def row_ok(kind: str, row: tuple) -> bool:
    """Is what the pin says true? portion: 28-32 g of protein; per100kcal: the number, rounded down."""
    _, tag, _, grams, p100, kcal = row
    if kind == "portion":
        return 28 <= grams * p100 / 100 <= 32
    return tag == f"{int(p100 / kcal * 100)}g"


def line(chart: dict) -> str:
    return ", ".join(f"{name} ({tag})" for name, tag, *_ in chart["rows"])


def make(cfg: dict, chart: dict, now, palette: int) -> dict | None:
    """Render one chart into data/pins and return its posted.json entry (None if a photo is missing)."""
    import make_pin
    import pexels
    photos = read_json(PHOTOS_FILE, {})
    if any(r[2] not in photos for r in chart["rows"]):
        log(f"chart {chart['slug']}: photos missing")
        return None
    items = [(name, tag, pexels.download(photos[key], width=800)) for name, tag, key, *_ in chart["rows"]]
    guid = f"chart-{now:%Y%m%d-%H}"
    make_pin.render_roundup(cfg, chart["head"], chart["sub"], items, DATA / "pins" / f"{guid}.jpg",
                            palette=palette, numbers=False)
    log(f"CHART {guid}: {chart['title']}")
    return {
        "pin_id": guid, "via": "rss", "slot": guid, "slug": f"c/{chart['slug']}", "kind": "image", "variant": 0,
        "board": chart["board"], "title": chart["title"][:100],
        "description": f"{chart['text']}: {line(chart)}. Values from USDA data. Save this chart for your next grocery list."[:500],
        "alt_text": f"Protein chart: {line(chart)}"[:500],
        "link": f"{cfg['site']['base_url']}/c/{chart['slug']}/?pin={guid}", "image": f"pins/{guid}.jpg",
        "posted_at": now.isoformat(), "hook_type": "chart", "hook_type_kw": chart["title"], "layout": "chart", "palette": palette,
    }


if __name__ == "__main__":
    import pexels
    have, out = read_json(PHOTOS_FILE, {}), {}
    for key, (query, must) in FOODS.items():
        if key not in have:
            out[key] = pexels.find_photos([query], [must], set(), want=5)
            log(f"{key}: {len(out[key])} candidates")
    write_json(CANDIDATES_FILE, out)
