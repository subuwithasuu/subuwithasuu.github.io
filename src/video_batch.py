"""Weekly video pins (runs on GitHub Actions, your Mac can be off).

RSS auto-publish only carries images, so video pins go through Pinterest's bulk
.csv upload instead:
  1. this script tops the pool up to `video_batch.per_week` ready videos
     (one per recipe that has no video yet, boards balanced), renders them with the
     free Kokoro voice + recipe photos, and saves them to build/videos_out/
  2. the workflow uploads them to the GitHub release "videos"; the site build copies
     that release into /videos/ so each file has a public URL Pinterest can fetch
  3. the Mac uploader (scripts/mac_video_upload.py) turns the ready videos into a
     .csv with publish dates spread over the week and uploads it to Pinterest

State: data/state/videos.json, one entry per video:
  {id, slug, board, variant, title, description, link, keywords, file,
   status: ready|uploaded|failed, created, uploaded_at?, publish_at?}

  python src/video_batch.py            # render what is missing
  python src/video_batch.py --prune    # list release files older than keep_days after upload
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timedelta

from common import BUILD, DATA, load_config, load_recipes, log, now_utc, read_json, recipe_url, write_json

VIDEOS_FILE = DATA / "state" / "videos.json"
OUT = BUILD / "videos_out"


def pick(cfg: dict, pool: list[dict], n: int) -> list[dict]:
    # a recipe can get a new video (new look + music) 4 weeks after its last one
    recent = now_utc() - timedelta(days=28)
    done = {v["slug"] for v in pool if v["status"] != "failed"
            and datetime.fromisoformat(v.get("created") or v.get("uploaded_at") or now_utc().isoformat()) > recent}
    recipes = [r for r in load_recipes() if r.get("video_script") and r.get("photos")
               and r["slug"] not in done]
    recipes.sort(key=lambda r: r.get("created", ""), reverse=True)
    per_board = Counter(v["board"] for v in pool)
    chosen = []
    while recipes and len(chosen) < n:            # always take from the least-covered board
        r = min(recipes, key=lambda r: per_board[r["board"]])   # ties: newest first
        recipes.remove(r)
        per_board[r["board"]] += 1
        chosen.append(r)
    return chosen


LIST_EVERY = 4                                    # every 4th video is a trending list video


def make_lists(cfg: dict, pool: list[dict], n: int) -> int:
    """'6 High Protein Breakfast Ideas' videos: dishes with checked photos, ending on the grid pin."""
    import random
    import make_pin
    import make_video
    import pexels
    import roundups
    from common import STATE_DIR, board_slug
    OUT.mkdir(parents=True, exist_ok=True)
    checks = read_json(STATE_DIR / "photo_checks.json", {})
    recipes = load_recipes()
    used = Counter(v.get("list_kw") for v in pool if v.get("list_kw"))
    made = 0
    for kw, boards in sorted(roundups.KEYWORDS, key=lambda k: used[k[0]]):
        if made >= n:
            break
        rng = random.Random(f"{kw}{now_utc():%Y%m%d}")
        rs = [r for r in recipes if r["board"] in boards and r.get("protein_g")]
        rng.shuffle(rs)
        items = []
        for r in rs:                                # only photos the photo check already approved
            ph = next((p for p in r.get("photos", [])[:4] if checks.get(str(p["id"])) is True), None)
            if ph and len(items) < 6:
                items.append((roundups.short_name(r["title"]), r["protein_g"], pexels.download(ph, width=1400)))
        if len(items) < 4:
            continue
        items = items[:6] if len(items) >= 6 else items[:4]
        title = f"{len(items)} {kw}"
        vid = f"v-list-{board_slug(kw)}-{used[kw] + 1}"
        try:
            grid = make_pin.render_roundup(cfg, title, f"{min(g for _, g, _ in items)}g+ protein each",
                                           items, BUILD / "video" / f"{vid}-grid.jpg",
                                           palette=roundups.LIGHT[used[kw] % len(roundups.LIGHT)])
            src = make_video.render_list(cfg, title, items, grid, BUILD / "videos" / f"{vid}.mp4", vid)
        except Exception as e:
            log(f"ERROR list {kw}: {e}")
            continue
        dest = OUT / f"{vid}.mp4"
        src.replace(dest)
        names = ", ".join(nm for nm, _, _ in items)
        slug = board_slug(boards[0])
        pool.append({
            "id": vid, "slug": f"c/{slug}", "board": boards[0], "list_kw": kw,
            "title": f"{title} (High Protein Recipes)"[:100],
            "description": f"{title}: {names}. Real recipes with protein per serving. Save this list for your next meal plan."[:500],
            "link": f"{cfg['site']['base_url']}/c/{slug}/?pin={vid}",
            "keywords": f"{kw.lower()}, high protein recipes, high protein meals",
            "file": dest.name, "status": "ready", "created": now_utc().isoformat(),
        })
        used[kw] += 1
        made += 1
        log(f"VIDEO {dest.name} ({dest.stat().st_size / 1e6:.1f} MB) list -> {boards[0]}")
    return made


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prune", action="store_true")
    a = ap.parse_args()
    cfg = load_config()
    vb = cfg["video_batch"]
    pool = read_json(VIDEOS_FILE, [])

    if a.prune:                                   # print release files that can go
        cutoff = now_utc() - timedelta(days=vb["keep_days"])
        for v in pool:
            if v["status"] == "uploaded" and datetime.fromisoformat(v["uploaded_at"]) < cutoff \
                    and not v.get("pruned"):
                print(v["file"])
                v["pruned"] = True
        write_json(VIDEOS_FILE, pool)
        return 0

    ready = sum(v["status"] == "ready" for v in pool)
    need = max(0, vb["per_week"] - ready)
    log(f"{ready} videos ready, rendering {need}")
    if not need:
        return 0
    import make_video
    OUT.mkdir(parents=True, exist_ok=True)
    made = make_lists(cfg, pool, need // LIST_EVERY)
    for r in pick(cfg, pool, need - made):
        k = sum(v["slug"] == r["slug"] for v in pool if v["status"] != "failed")
        vid = f"v-{r['slug'][:60]}" + (f"-{k + 1}" if k else "")
        variant = len([v for v in pool if v["board"] == r["board"]]) % len(r["pin_variants"])
        pv = r["pin_variants"][variant]
        try:
            src = make_video.render_for_recipe(cfg, r, seed=vid, variant=variant)
        except Exception as e:                     # bad photo, voice hiccup: skip this recipe
            log(f"ERROR {r['slug']}: {e}")
            pool.append({"id": vid, "slug": r["slug"], "board": r["board"], "status": "failed",
                         "error": str(e)[:300], "created": now_utc().isoformat()})
            continue
        dest = OUT / f"{vid}.mp4"
        src.replace(dest)
        pool.append({
            "id": vid, "slug": r["slug"], "board": r["board"], "variant": variant,
            "title": pv["title"][:100], "description": pv["description"][:500],
            "link": f"{recipe_url(cfg, r)}?pin={vid}",
            "keywords": ", ".join(r.get("keywords", [])[:8]),
            "file": dest.name, "status": "ready", "created": now_utc().isoformat(),
        })
        made += 1
        log(f"VIDEO {dest.name} ({dest.stat().st_size / 1e6:.1f} MB) -> {r['board']}")
    write_json(VIDEOS_FILE, pool)
    log(f"rendered {made}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
