"""Daily: write the spoken script of Eclipse video pins from REAL hooks, better every day.

Run by the GitHub workflow eclipse_scripts.yml (Gemini key lives there). Result:
data/state/eclipse_scripts.json = {slug: {hook, hook_type, payoff, cta, day, source}}; the Mac job
(scripts/mac_eclipse.py) renders from it. Every day the prompt gets the latest learning data:
  - hook types that won (hooks.winners) and the real Pinterest searches (hooks.prompt_rules)
  - the best-scoring pins so far (learnings top10) to imitate, and the worst (bottom10) to avoid
The same checks as for pin text (hooks.check_hooks) run on every line, so numbers stay true.
No Gemini (quota, no key): fallback() builds the script from the recipe's own checked pin hooks.
"""
from __future__ import annotations

import json
import sys
from datetime import timedelta

from common import STATE_DIR, load_recipes, log, now_utc, read_json, write_json
from hooks import HOOK_TYPES, check_hooks, prompt_rules

SCRIPTS_FILE = STATE_DIR / "eclipse_scripts.json"
LEARN_FILE = STATE_DIR / "learnings.json"
BATCH = 8                       # recipes scripted per day (the Mac renders 2-4 a day)
CTA = "Save it for later"


def _weights() -> dict:
    return (read_json(LEARN_FILE, {}).get("weights") or {}).get("hook_type") or {}


def fallback(recipe: dict) -> dict:
    """No AI: use the recipe's own pin hook with the best learned hook type (already fact-checked)."""
    w = _weights()
    vs = sorted(recipe.get("pin_variants") or [], key=lambda v: -w.get(v.get("hook_type"), 1.0))
    v = vs[0] if vs else {"hook_type": "number", "overlay": recipe["title"], "subline": ""}
    payoff = v.get("subline") or (f"{recipe['protein_g']} grams of protein" if recipe.get("protein_g") else "")
    return {"hook": v["overlay"], "hook_type": v.get("hook_type", "number"), "payoff": payoff,
            "cta": CTA, "source": "fallback"}


def valid(recipe: dict, s: dict) -> list[str]:
    """Errors (empty = ok) from the same hook rules as pin text; plus length limits for speech."""
    if not all(isinstance(s.get(k), str) and s[k].strip() for k in ("hook", "payoff", "cta")):
        return ["missing hook/payoff/cta"]
    fake = {**recipe, "pin_variants": [{"hook_type": s.get("hook_type"), "title": s["hook"],
                                         "overlay": s["hook"], "subline": s["payoff"],
                                         "description": s["cta"]}]}
    errs, _ = check_hooks(fake)
    if len(s["payoff"].split()) > 7:
        errs.append("payoff too long")
    if not 2 <= len(s["cta"].split()) <= 6:
        errs.append("cta must be 2-6 words")
    return errs


def _examples() -> str:
    L = read_json(LEARN_FILE, {})
    best = [p["title"] for p in L.get("top10", [])[:5]]
    worst = [p["title"] for p in L.get("bottom10", [])[:3]]
    out = ""
    if best:
        out += "Pins that performed BEST so far (copy what works, do not copy the words): " + " | ".join(best) + "\n"
    if worst:
        out += "Pins that performed worst (avoid this kind of hook): " + " | ".join(worst) + "\n"
    return out


def candidates(n: int) -> list[dict]:
    """Recipes the Mac will render soon: no Eclipse video in the last 28 days, newest, board-balanced."""
    pool = read_json(STATE_DIR / "videos.json", [])
    recent = now_utc() - timedelta(days=28)
    done = {v["slug"] for v in pool if v.get("style") == "eclipse" and v["status"] != "failed"
            and (v.get("created") or "") > recent.isoformat()}
    rs = [r for r in load_recipes() if r.get("photos") and r.get("protein_g") and r["slug"] not in done]
    rs.sort(key=lambda r: r.get("created", ""), reverse=True)
    out, per_board = [], {}
    while rs and len(out) < n:
        r = min(rs, key=lambda r: per_board.get(r["board"], 0))
        rs.remove(r)
        per_board[r["board"]] = per_board.get(r["board"], 0) + 1
        out.append(r)
    return out


def write_scripts(gem, recipes: list[dict]) -> dict:
    facts = [{"slug": r["slug"], "dish": r["title"], "board": r["board"], "protein_g": r["protein_g"],
              "total_minutes": r["total_minutes"], "servings": r.get("servings")} for r in recipes]
    prompt = f"""Write the spoken script for a 15-second vertical Pinterest video (moving posters, a voice
reads each line, the words appear big on screen). One script per recipe below.

{prompt_rules()}
{_examples()}
Per recipe return: "hook" = the FIRST spoken line, 3-7 words, one of the hook types above, the best
Pinterest search phrase that fits the dish; "hook_type"; "payoff" = the 2nd line, <=6 words, one true fact
(protein grams or minutes) said plainly; "cta" = 3-5 words that end on a strong word, e.g. "{CTA}".
Use only protein_g and total_minutes as numbers. No price, no calories, no hype words.

RECIPES: {json.dumps(facts)}

Return JSON: [{{"slug": "...", "hook_type": "...", "hook": "...", "payoff": "...", "cta": "..."}}]"""
    out = {}
    got = gem.generate_json(prompt, temperature=0.8)
    by = {r["slug"]: r for r in recipes}
    for g in got if isinstance(got, list) else []:
        r = by.get(g.get("slug"))
        if not r or g.get("hook_type") not in HOOK_TYPES:
            continue
        errs = valid(r, g)
        if errs:
            log(f"eclipse script rejected {g['slug']}: {errs[:2]}")
            continue
        out[r["slug"]] = {k: g[k].strip() for k in ("hook", "hook_type", "payoff", "cta")} | {"source": "gemini"}
    return out


def run(gem=None, n: int = BATCH) -> dict:
    day = now_utc().date().isoformat()
    recipes = candidates(n)
    new = {}
    if gem is not None and recipes:
        try:
            new = write_scripts(gem, recipes)
        except Exception as e:                      # quota / bad JSON: fall back, never fail the job
            log(f"eclipse scripts: Gemini failed ({str(e)[:120]}), using fallback")
    state = {s: v for s, v in read_json(SCRIPTS_FILE, {}).items()
             if v.get("day", "") >= (now_utc() - timedelta(days=14)).date().isoformat()}
    for r in recipes:
        state[r["slug"]] = {**(new.get(r["slug"]) or fallback(r)), "day": day}
    write_json(SCRIPTS_FILE, state)
    log(f"eclipse scripts: {len(new)} from Gemini, {len(recipes) - len(new)} fallback, {len(state)} stored")
    return state


if __name__ == "__main__":
    from common import load_config
    from gemini import Gemini
    cfg = load_config()
    try:
        gem = Gemini(cfg)
    except Exception as e:
        log(f"no Gemini ({e}); fallback only")
        gem = None
    run(gem)
    sys.exit(0)
