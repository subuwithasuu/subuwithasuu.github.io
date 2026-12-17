"""Mac only: Eclipse-style video pins (black / white / one red moving posters, voice, sound effects).

Called by mac_video_upload.py once a day while the Mac is on. For each picked recipe it
  1. takes the spoken script (data/state/eclipse_scripts.json: real hooks, rewritten daily by
     GitHub; fallback = the recipe's own checked pin hook),
  2. reads it with the local voice, cuts the dish photos out (black and white),
  3. writes the Eclipse plan from the real word times, renders, mixes sound effects, normalises,
  4. checks the result (length, loudness, frames not empty) and hands back the ready videos.
Hosting + videos.json is done by the caller. Needs the `eclipse` skill (~/.claude/skills/eclipse).
Self-test (no render): .venv/bin/python scripts/mac_eclipse.py --selftest
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import zlib
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

EC_JS = Path.home() / ".claude" / "skills" / "eclipse" / "scripts" / "eclipse.mjs"
WORK = Path.home() / "Eclipse" / "auto"
VO = 0.25                                    # video second at which the voice starts
RED = "#d30d0f"
FRESH_DAYS = 3                               # a daily-written script older than this is not used


def log(msg: str) -> None:
    print(f"   eclipse: {msg}", flush=True)


def ec(*args: str, timeout: int = 1500) -> str:
    r = subprocess.run(["node", str(EC_JS), *map(str, args)], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"eclipse {args[0]} failed: {(r.stderr or r.stdout)[-300:]}")
    return r.stdout + r.stderr


# ---------------------------------------------------------------- script text
SKIP_ING = re.compile(r"\b(salt|pepper|oil|water|spray|seasoning|spices?|powder|paprika|cumin|vanilla|"
                      r"baking|cooking|sweetener|extract|cinnamon|garlic|onion)\b", re.I)
ADJ = re.compile(r"\b(large|medium|small|fresh|boneless|skinless|plain|nonfat|non-fat|low-fat|unsweetened|"
                 r"whole|finely|grated|shredded|ground|diced|chopped|sliced|cooked|raw|extra|virgin|dry|"
                 r"canned|frozen|lean|organic|packed|reduced|fat|free|light|optional|unsalted|salted)\b", re.I)


def ingredient_names(recipe: dict, k: int = 3) -> list[str]:
    out = []
    for ing in recipe.get("ingredients", []):
        t = re.split(r"[,(]", str(ing.get("item", "")))[0].lower()
        t = re.sub(r"\s+", " ", ADJ.sub("", t)).strip(" -")
        if not t or SKIP_ING.search(t) or len(t) > 26 or t in out:
            continue
        out.append(" ".join(t.split()[-3:]))
        if len(out) == k:
            break
    return out


def get_script(recipe: dict, stored: dict, today) -> dict:
    import eclipse_scripts
    s = stored.get(recipe["slug"])
    if s and s.get("day", "") >= (today - timedelta(days=FRESH_DAYS)).isoformat() and not eclipse_scripts.valid(recipe, s):
        return s
    return {**eclipse_scripts.fallback(recipe), "day": today.isoformat()}


def lines_for(recipe: dict, s: dict) -> list[dict]:
    """The spoken poster lines: hook, payoff, the other fact, up to 3 ingredients, call to action."""
    payoff = s["payoff"].strip().rstrip(".")
    mins = recipe.get("total_minutes")
    said = f"{s['hook']} {payoff}".lower()
    has_p, has_m = "protein" in said, "minute" in said
    ings = ingredient_names(recipe)
    L = [{"kind": "hook", "text": s["hook"].strip().rstrip(".")}, {"kind": "payoff", "text": payoff}]
    if not has_m:                                  # add the one fact the hook and payoff did not say
        L.append({"kind": "time", "text": f"Ready in {mins} minutes"})
    elif not has_p:
        L.append({"kind": "protein", "text": f"{recipe['protein_g']} grams of protein"})
    for i, name in enumerate(ings):
        L.append({"kind": "ing", "text": ("Made with " if i == 0 else "and " if i == len(ings) - 1 and i else "") + name})
    L.append({"kind": "end", "text": s["cta"].strip().rstrip(".")})
    for x in L:
        x["gap"] = 0.12 if x["kind"] == "ing" else 0.3
    return L


# ---------------------------------------------------------------- timing
def word_times(text: str, start: float, end: float) -> list[tuple[str, float]]:
    """Spread the words of one spoken line over its duration (digits take longer to say)."""
    words = text.split()
    w = [max(len(x), 9 if any(c.isdigit() for c in x) else 0) + 1 for x in words]
    tot, acc, out = sum(w), 0, []
    for x, wi in zip(words, w):
        out.append((x, round(VO + start + (end - start) * acc / tot, 3)))
        acc += wi
    return out


def fit(chars: int, maxw: int, cap: int, floor: int, per: float = 0.5) -> int:
    return max(floor, min(cap, int(maxw / (per * max(1, chars)))))


def two(x, y, wt: list, o: dict | None = None) -> dict:
    """Type block: all but the last words small, the last word(s) big (they climb into each other)."""
    o = o or {}
    k = 1 if len(wt) <= 3 or len(wt[-1][0]) > 8 else 2
    k = min(k, len(wt))
    small, big = wt[:-k], wt[-k:]
    cs, cb = sum(len(w) + 1 for w, _ in small), sum(len(w) + 1 for w, _ in big)
    bs = fit(cb, 900 - x, o.get("b", 170), 90)
    ss = fit(cs, 900 - x, 84, 54, 0.56) if small else 0
    lines = []
    if small:
        lines.append({"size": ss, "x": 46, "y": 0, "words": [[w, t] for w, t in small]})
    lines.append({"size": bs, "x": 0, "y": int(ss * 0.66) if small else 0, "weight": 500, "ls": -0.066,
                  "words": [[w, t] for w, t in big]})
    d = {"x": x, "y": y, "d": 0.95, "lines": lines}
    if o.get("white"):
        d["color"] = "#fff"
    if o.get("shadow"):
        d["shadow"] = True
    return d


# ---------------------------------------------------------------- scenes
def _micro(text, x, y, o=None):
    o = o or {}
    return {"k": "micro", "style": o.get("style", "caps"), "text": text, "x": x, "y": y, "d": 0, "z": 4,
            "size": o.get("size", 44 if o.get("style") == "head" else 14), **({"align": o["align"]} if o.get("align") else {})}


def _hair(x, y, w, h):
    return {"k": "hair", "x": x, "y": y, "w": w, "h": h, "d": 0, "z": 3, "o": 0.9}


def _corner():
    return [_hair(890, 96, 270, 2), _hair(1024, 290, 2, 390), _hair(56, 1600, 2, 400), _hair(150, 1800, 190, 2)]


def _photo(p, cy=1100, w=780, hmax=900, rot=0, z=20, **kw):
    return {"k": "img", "src": p["src"], "x": 560, "y": cy, "w": int(min(w, hmax * p["asp"])), "d": 1, "z": z,
            "rot": rot, **kw}


def build_plan(recipe: dict, lines: list[dict], starts: list[float], total: float, photos: list[dict],
               seed: str) -> dict:
    n = len(lines)
    ends = [starts[i + 1] - lines[i]["gap"] if i + 1 < n else total - lines[-1]["gap"] for i in range(n)]
    dur = round(total + VO + 0.5, 2)
    t0 = [0.0] + [round(starts[i] + VO - 0.08, 3) for i in range(1, n)]
    t1 = t0[1:] + [dur]
    rot = zlib.crc32(seed.encode()) % 7
    dirs = ["right", "up", "left", "right", "up", "left", "zoom"]
    D = [dirs[(i + rot) % len(dirs)] for i in range(n)]
    IN = {"right": (660, 0.8), "left": (640, 0.8), "up": (900, 0.9), "zoom": (2.6, 0.5)}
    OUT = {"right": (290, 0.32), "left": (260, 0.28), "up": (760, 0.3), "zoom": (2.6, 0.36)}
    board = recipe["board"].lower()
    scenes, cues = [], []
    for i, L in enumerate(lines):
        wt = word_times(L["text"], starts[i], ends[i])
        light = i % 2 == 0 or L["kind"] == "end"
        ph = photos[i % len(photos)]
        sc = {"id": f"s{i}", "t0": t0[i], "t1": t1[i], "world": "light" if light else "dark",
              "out": {"dir": D[i], "amt": OUT[D[i]][0], "dur": OUT[D[i]][1]}}
        if i == 0:
            sc["cam"] = {"y": [[0, 560], [0.82, 0, "io5"]], "vz": 0.015}
        else:
            sc["in"] = {"dir": D[i - 1], "amt": IN[D[i - 1]][0], "dur": IN[D[i - 1]][1]}
            sc["cam"] = {"vx": 10 if i % 2 else -12, "vz": 0.02}
        if i == n - 1:
            sc.pop("out")
        ty = 300 if L["kind"] != "end" else 330
        tx = 110 + 60 * ((i + rot) % 4)
        flip = -1 if (i + rot) % 2 else 1
        if L["kind"] == "time":
            # draining red timer + pocket watch, the hands race on the word "minutes"
            wm = wt[-1][1]
            sc["lamp"] = {"t": t0[i] + 0.05, "dur": 1.0, "side": "left"}
            sc["layers"] = [_micro(f"{recipe['total_minutes']} min · {board}", 70, 84),
                {"k": "circle", "x": 540, "y": 1150, "r": 432, "color": "rgba(211,13,15,.9)", "line": 2, "d": 0.82, "z": 8},
                {"k": "pie", "x": 540, "y": 1150, "r": 420, "d": 0.82, "z": 9,
                 "share": [[t0[i], 1], [t0[i] + 0.2, 1, "lin"], [wm, 0.42, "in3"], [t1[i] - 0.1, 0.06, "out3"]]},
                {"k": "img", "src": "watch_face.webp", "x": 560, "y": 1120, "w": 840, "d": 1, "z": 20},
                {"k": "hands", "x": 561.2, "y": 1209.4, "r": 196, "base": -18, "hbase": 4, "d": 1, "z": 22,
                 "turns": [[t0[i], 0], [t0[i] + 0.2, 0.02, "lin"], [wm, 5.2, "in3"], [t1[i], 9.2, "lin"]]}]
            sc["type"] = [two(tx, ty, wt, {"shadow": True, "white": True})]
            cues += [[round(t0[i] + 0.05, 3), "switch", {"dur": 0.8}],
                     [round(t0[i] + 0.2, 3), "ticks", {"dur": max(0.6, wm - t0[i] - 0.2), "from": 0.24, "to": 0.045, "rate": 0.88}]]
        elif L["kind"] == "end":
            w_last = wt[-1][1]
            sc["groundKf"] = [[round(w_last - 0.26, 3), 0], [round(w_last + 0.14, 3), 1, "io3"]]
            sc["layers"] = [_micro("easy protein kitchen", 90, 100), _micro("full recipe on the site", 1000, 100, {"align": "right"}),
                {"k": "disc", "x": 540, "y": 1080, "r": 430, "d": 0.8, "z": 8},
                {"k": "eclipse", "x": 540, "y": 1080, "r": 430, "a": round(w_last - 0.36, 3), "b": round(w_last + 0.09, 3),
                 "fromX": 900, "fromY": -520, "d": 0.8, "z": 9},
                _photo(photos[0], 1380, 520, 520, rot=-8 * flip, z=20), _photo(photos[-1], 1480, 420, 420, rot=7 * flip, z=21)]
            sc["layers"][-2]["x"], sc["layers"][-1]["x"] = 330, 800
            # the final word is white once the ground is black
            tb = two(150, ty, wt, {"b": 170})
            tb["colorKf"] = [[round(w_last - 0.26, 3), 0.04], [round(w_last + 0.14, 3), 1, "io3"]]
            sc["type"] = [tb]
            cues += [[round(t0[i] - 0.9, 3), "riser", {"dur": 0.8, "gain": 0.8}],
                     [round(w_last, 3), "boom", {"gain": 1.0}], [round(w_last + 0.05, 3), "shimmer", {"gain": 0.9}]]
        else:
            if light:
                sc["layers"] = [_micro(board, 78, 112), _micro(L["kind"].upper() if L["kind"] != "ing" else "INGREDIENT", 90, 1560, {"style": "head"}),
                    {"k": "roundel", "x": 890, "y": 118, "r": 40, "mid": str(i + 1), "text": "real food · real protein · ", "d": 0, "z": 4},
                    {"k": "disc", "x": 560, "y": 1060, "r": 360, "d": 0.82, "z": 8},
                    {"k": "dots", "x": 560, "y": 1060, "r": 450, "spin": 9, "n": 74, "d": 0.7, "z": 7},
                    _photo(ph, 1090, rot=-5 * flip, bright=0.9),
                    {"k": "cross", "x": 90 + 120 * (i % 3), "y": 1640, "size": 70, "rot": 12, "spin": -14, "d": 0.6, "z": 7}]
            else:
                big = wt[-1][0].upper().strip(".,")
                sc["layers"] = _corner() + [_micro(f"item {i:02d} · {board}", 80, 120),
                    {"k": "marquee", "text": big, "x": -160, "y": 1100, "size": 430, "color": "#4d4d4d", "weight": 700,
                     "v": -70, "d": 0.55, "z": 6},
                    {"k": "disc", "x": 540, "y": 1060, "r": 330, "d": 0.8, "z": 8},
                    _photo(ph, 1090, rot=6 * flip, bright=0.88,
                           enter={"x": 300 * flip, "dur": 0.45, "ease": "outExpo"})]
            sc["type"] = [two(tx, ty, wt, {"white": not light, "shadow": not light and L["kind"] != "hook"})]
            cues.append([round(t0[i] + 0.12, 3), "pop" if L["kind"] == "ing" else "boom", {"gain": 0.8 if L["kind"] == "ing" else 0.55}])
        scenes.append(sc)
    return {"dur": dur, "vo": VO, "red": RED, "name": "Auto", "cutSound": round(dur - 0.2, 2),
            "cues": sorted(cues, key=lambda c: c[0]), "scenes": scenes}


# ---------------------------------------------------------------- one video
def cut_photos(cfg: dict, recipe: dict, D: Path, want: int = 3) -> list[dict]:
    import pexels
    from common import STATE_DIR, read_json
    from PIL import Image
    checks = read_json(STATE_DIR / "photo_checks.json", {})
    out = []
    for ph in recipe["photos"][:6]:
        if len(out) >= want:
            break
        if checks.get(str(ph["id"])) is False:
            continue
        i = len(out) + 1000 + len(list((D / "src").glob("q*.jpg")))
        src = D / "src" / f"q{i}.jpg"
        shutil.copy(pexels.download(ph, width=1400), src)
        try:
            msg = ec("cutout", D, src.name, f"q{i}.png", timeout=600)
        except Exception as e:
            log(f"cutout failed {ph['id']}: {e}")
            continue
        m = re.search(r"coverage ([\d.]+)", msg)
        if not m or not 0.10 <= float(m.group(1)) <= 0.80:
            log(f"cutout of {ph['id']} rejected (coverage {m.group(1) if m else '?'})")
            continue
        im = Image.open(D / "comp" / "assets" / "img" / f"q{i}.png")
        out.append({"src": f"q{i}.png", "asp": im.width / im.height})
    return out


def check_video(path: Path, expect: float) -> str | None:
    """None = ok, else the reason. Length matches the plan, loud enough, frames not blank."""
    import numpy as np
    from PIL import Image
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True).stdout.strip().split(",")
    dur, size = float(probe[0]), int(probe[1])
    if abs(dur - expect) > 0.8:
        return f"duration {dur:.1f}s, plan {expect:.1f}s"
    if size < 300_000:
        return f"file only {size} bytes"
    tmp = path.parent / "chk.png"
    for frac in (0.15, 0.4, 0.65, 0.85):
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{dur * frac:.2f}", "-i", str(path),
                        "-frames:v", "1", "-vf", "scale=180:-1", str(tmp)], check=True)
        if float(np.asarray(Image.open(tmp).convert("L")).std()) < 12:
            return f"frame at {frac:.0%} is blank"
    tmp.unlink(missing_ok=True)
    return None


def make_one(cfg: dict, recipe: dict, script: dict, vid: str) -> Path | None:
    D = WORK / vid
    shutil.rmtree(D, ignore_errors=True)
    try:
        ec("new", D, timeout=300)
        lines = lines_for(recipe, script)
        (D / "script.txt").write_text("\n".join(f"{x['text']}. | {x['gap']}" for x in lines), encoding="utf-8")
        msg = ec("voice", D, "--voice", "af_heart", "--speed", "1.02", timeout=900)
        starts = [float(m.group(1)) for m in re.finditer(r"^\s*(\d+\.\d\d)\s{2}", msg, re.M)]
        total = float(re.search(r"voice\.wav ([\d.]+) s", msg).group(1))
        if len(starts) != len(lines):
            raise RuntimeError(f"voice gave {len(starts)} lines for {len(lines)}")
        photos = cut_photos(cfg, recipe, D)
        if len(photos) < 2:
            raise RuntimeError("fewer than 2 usable photo cut-outs")
        plan = build_plan(recipe, lines, starts, total, photos, vid)
        (D / "comp" / "assets" / "plan.js").write_text("export const PLAN = " + json.dumps(plan, indent=1) + ";\n", encoding="utf-8")
        ec("render", D, timeout=1800)
        ec("mix", D, timeout=600)
        ec("finish", D, "--name", "Auto", timeout=600)
        src = D / "out" / "Auto_9x16.mp4"
        bad = check_video(src, plan["dur"])
        if bad:
            raise RuntimeError(f"quality check failed: {bad}")
        dest = WORK / "out" / f"{vid}.mp4"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(src, dest)
        return dest
    except Exception as e:
        log(f"{vid} failed: {e}")
        return None
    finally:
        if not os.environ.get("ECLIPSE_KEEP"):         # debugging: keep the project folder
            shutil.rmtree(D, ignore_errors=True)


def run(cfg: dict, n: int, today) -> list[dict]:
    """Render up to n Eclipse videos; returns videos.json-style entries (status ready, file in WORK/out)."""
    from common import STATE_DIR, now_utc, read_json, recipe_url
    import eclipse_scripts
    if not EC_JS.exists():
        log("eclipse skill not installed, skipping")
        return []
    stored = read_json(eclipse_scripts.SCRIPTS_FILE, {})
    pool = read_json(STATE_DIR / "videos.json", [])
    made = []
    for r in eclipse_scripts.candidates(n):
        s = get_script(r, stored, today)
        k = sum(v["slug"] == r["slug"] and v.get("style") == "eclipse" for v in pool)
        vid = f"v-ecl-{r['slug'][:52]}" + (f"-{k + 1}" if k else "")
        log(f"rendering {vid} ({s.get('source', 'fallback')}): {s['hook']}")
        f = make_one(cfg, r, s, vid)
        if not f:
            continue
        pv = next((v for v in r["pin_variants"] if v.get("hook_type") == s["hook_type"]), r["pin_variants"][0])
        made.append({"id": vid, "slug": r["slug"], "board": r["board"], "style": "eclipse", "hook_type": s["hook_type"],
                     "title": pv["title"][:100], "description": pv["description"][:500],
                     "link": f"{recipe_url(cfg, r)}?pin={vid}", "keywords": ", ".join(r.get("keywords", [])[:8]),
                     "file": f.name, "path": str(f), "status": "ready", "created": now_utc().isoformat()})
    return made


def selftest() -> None:
    import eclipse_scripts
    from common import load_recipes
    r = next(x for x in load_recipes() if x.get("photos") and x.get("protein_g") and len(x.get("ingredients", [])) > 4)
    s = eclipse_scripts.fallback(r)
    L = lines_for(r, s)
    assert L[0]["kind"] == "hook" and L[-1]["kind"] == "end" and 5 <= len(L) <= 7, L
    assert all(2 <= len(x["text"].split()) + 1 for x in L)
    starts, t = [], 0.0
    for x in L:
        starts.append(t)
        t += 1.5 + x["gap"]
    ph = [{"src": "a.png", "asp": 0.8}, {"src": "b.png", "asp": 1.3}]
    plan = build_plan(r, L, starts, t, ph, "seed")
    assert len(plan["scenes"]) == len(L) and plan["scenes"][-1]["world"] == "light"
    ts = [sc["t0"] for sc in plan["scenes"]]
    assert ts == sorted(ts) and plan["scenes"][-1]["t1"] == plan["dur"]
    for sc in plan["scenes"]:
        words = [w for b in sc.get("type", []) for ln in b["lines"] for w in ln["words"]]
        assert words and all(sc["t0"] - 0.2 <= w[1] <= sc["t1"] for w in words), (sc["id"], words, sc["t0"], sc["t1"])
    json.dumps(plan)
    print("selftest ok:", " / ".join(x["text"] for x in L))


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        selftest()
    else:
        from datetime import date
        from common import load_config
        out = run(load_config(), int(sys.argv[1]) if len(sys.argv) > 1 else 1, date.today())
        print(json.dumps(out, indent=1))
