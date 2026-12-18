"""Recipe -> 3D 'exploded ingredients' page data for templates/news3d.html (video pins, no extra Gemini calls)."""
from __future__ import annotations

import re


def _name(s: str) -> str:
    s = re.sub(r"\([^)]*\)", "", s).strip(" ,")
    s = re.sub(r"\b(fresh|freshly|large|medium|small|low-fat|unsalted|fine|cracked|finely|chopped)\b", "", s, flags=re.I)
    s = " ".join(s.split())
    return (s[:1].upper() + s[1:])[:22].strip() or "Ingredient"


def page(r: dict, url: str, date: str) -> dict:
    ings = [i for i in r["ingredients"] if i.get("item")]
    ings.sort(key=lambda i: -float(re.sub(r"[^\d.]", "", str(i.get("metric") or "0")) or 0))   # biggest first
    parts = [{"name": _name(i["item"]),
              "detail": f"{i.get('metric') or (i['qty'] + ' ' + i['unit']).strip()} of {i['item']}".replace("  ", " ")}
             for i in ings[:6]]
    return {
        "field": "SCIENCE", "accent": "#FBBF24",
        "headline": f"{r['protein_g_per_serving']} g protein: {r['title']}",
        "stat": f"{r['protein_g_per_serving']} g",
        "facts": [f"{r['protein_g_per_serving']} g protein per serving, {r['servings']} servings.",
                  f"Ready in {r['total_minutes']} minutes.",
                  (r.get("tips") or ["Made from simple ingredients."])[0]],
        "why": r.get("description", ""), "kind": "stack", "maker": "Easy Protein Kitchen",
        "parts": parts, "source": "Easy Protein Kitchen", "link": url, "date": date, "disclaimer": "",
    }
