"""Mac job: post the next ready news item (infographic + text) to X, in the Mac's own logged-in Chrome.

  .venv/bin/python scripts/mac_social.py --login      # once: log in to X in the window that opens (you type the password)
  .venv/bin/python scripts/mac_social.py --dry-run    # fill the composer, screenshot, do NOT post
  .venv/bin/python scripts/mac_social.py              # what launchd runs every 15 min: posts if a slot is due

Slots (config.yaml news.post_slots_local, Mac time): after each slot passes, the next ready item of
data/state/news_queue.json goes out, at most one per run, at most one per slot per day. X has no free API,
so this drives x.com like a person; keep it to 1-3 posts a day on your own account, no likes/follows/replies.
"""
from __future__ import annotations

import argparse
import fcntl
import random
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mac_video_upload as mv  # noqa: E402  (log, git, commit_push, wait_for_network, notify)
from common import load_config, read_json, write_json  # noqa: E402

ROOT = mv.ROOT
HOME = Path.home() / "Library" / "Application Support" / "EasySocial"
PROFILE = HOME / "chrome-profile"
QUEUE = ROOT / "data" / "state" / "news_queue.json"
MARK = HOME / "logged_in"
VIDEOS = HOME / "video"
SPECS = ROOT / "data" / "news" / "specs"
STUDIO = ROOT.parent / "social-motion-studio"


def page_url(item: dict) -> str:
    return f"{load_config()['site']['base_url']}/n/{item['id']}/"


def render_video(item: dict) -> Path | None:
    """The item's motion post from the sibling project social-motion-studio, or None. The story itself is a small JSON
    written by the AI of the session (rules: social-motion-studio/AGENTS.md): data/news/specs/<id>.json."""
    import requests
    spec, out = SPECS / f"{item['id']}.json", VIDEOS / f"{item['id']}.motion.mp4"
    try:
        if requests.head(page_url(item), timeout=20, allow_redirects=True).status_code != 200:   # the post links to it
            mv.log(f"{item['id']}: page not live yet")
            return None
    except requests.RequestException as e:
        mv.log(f"{item['id']}: page check failed: {str(e)[:100]}")
        return None
    if not spec.exists():
        mv.log(f"{item['id']}: needs {spec.relative_to(ROOT)} (write it by {STUDIO}/AGENTS.md)")
        return None
    if out.exists() and out.stat().st_mtime >= spec.stat().st_mtime:
        return out
    VIDEOS.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([shutil.which("node") or "/opt/homebrew/bin/node", str(STUDIO / "render.mjs"), "--spec", str(spec),
                        "--out", str(out)], cwd=STUDIO, capture_output=True, text=True)
    if r.returncode:
        mv.log(f"{item['id']}: motion render refused:\n{(r.stderr or r.stdout)[-1200:]}")
        return None
    return out


def due(queue: list[dict], slots: list[str], now: datetime) -> dict | None:
    """The item to post now (Mac local time `now`), or None."""
    today = f"{now:%F}"
    k = sum(1 for q in queue if q["status"] == "posted" and q.get("posted_local", "")[:10] == today)
    if k >= len(slots):
        return None
    hh, mm = map(int, slots[k].split(":"))
    if now < now.replace(hour=hh, minute=mm, second=0, microsecond=0):
        return None
    oldest = f"{datetime.now(timezone.utc) - timedelta(days=1):%F}"        # older items are stale news
    ready = [q for q in queue if q["status"] == "ready" and q["day"] >= oldest]
    return min(ready, key=lambda q: q["id"]) if ready else None


def open_browser(p):
    PROFILE.mkdir(parents=True, exist_ok=True)
    return p.chromium.launch_persistent_context(
        str(PROFILE), channel="chrome", headless=False, viewport={"width": 1280, "height": 900},
        args=["--window-position=-2000,0"] if not ARGS.login else [])


def logged_in(ctx) -> bool:
    return any(c["name"] == "auth_token" for c in ctx.cookies("https://x.com"))


def login_flow() -> bool:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        ctx = open_browser(p)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://x.com/i/flow/login")
        page.bring_to_front()
        mv.log("waiting for X login in the helper window (up to 30 min)")
        ok = False
        for _ in range(900):
            time.sleep(2)
            try:
                if logged_in(ctx):
                    ok = True
                    time.sleep(3)
                    break
            except Exception:                          # window closed
                break
        try:
            ctx.close()
        except Exception:
            pass
    if ok:
        HOME.mkdir(parents=True, exist_ok=True)
        MARK.write_text(datetime.now().isoformat())
    mv.log("X login saved" if ok else "login not finished")
    return ok


def post_x(item: dict, dry: bool) -> bool:
    from playwright.sync_api import sync_playwright
    media = render_video(item)
    if not media:
        return False
    text = f"{item['x_text']}\n\nExplore it in 3D: {page_url(item)}"
    with sync_playwright() as p:
        ctx = open_browser(p)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            if not logged_in(ctx):
                mv.log("X not logged in: run scripts/mac_social.py --login")
                MARK.unlink(missing_ok=True)
                return False
            page.goto("https://x.com/compose/post", wait_until="domcontentloaded")
            box = page.locator('[data-testid="tweetTextarea_0"]')
            box.wait_for(timeout=40000)
            box.click()
            page.keyboard.type(text, delay=random.randint(15, 45))
            page.set_input_files('input[data-testid="fileInput"]', str(media))
            page.locator('[data-testid="attachments"]').wait_for(timeout=40000)
            btn = page.locator('[data-testid="tweetButton"]')
            page.wait_for_function("() => { const b = document.querySelector('[data-testid=\"tweetButton\"]');"
                                   " return b && !b.disabled && b.getAttribute('aria-disabled') !== 'true'; }",
                                   timeout=180000)
            if dry:
                shot = HOME / f"dry-run-{datetime.now():%Y%m%d-%H%M}.png"
                page.screenshot(path=str(shot))
                mv.log(f"dry run ok, composer filled, screenshot {shot}")
                return True
            time.sleep(random.uniform(2, 5))
            btn.click()
            page.wait_for_function("() => !location.pathname.includes('compose')", timeout=30000)
            time.sleep(3)
            return True
        except Exception as e:
            shot = HOME / f"fail-{datetime.now():%Y%m%d-%H%M}.png"
            try:
                page.screenshot(path=str(shot))
            except Exception:
                pass
            mv.log(f"X post failed: {str(e)[:200]} (screenshot {shot})")
            return False
        finally:
            try:
                ctx.close()
            except Exception:
                pass


def selftest() -> None:
    now = datetime(2026, 12, 18, 17, 0)
    today = datetime.now(timezone.utc).strftime("%F")
    q = [{"id": "a", "day": today, "status": "ready"}, {"id": "b", "day": today, "status": "ready"}]
    slots = ["16:30", "18:00"]
    assert due(q, slots, now.replace(hour=16, minute=0)) is None          # before the first slot
    assert due(q, slots, now)["id"] == "a"
    q[0].update(status="posted", posted_local="2026-12-18T16:40")
    assert due(q, slots, now) is None                                      # second slot not yet
    assert due(q, slots, now.replace(hour=18, minute=5))["id"] == "b"
    q[1].update(status="posted", posted_local="2026-12-18T18:06")
    assert due(q, slots, now.replace(hour=23)) is None                     # both slots used
    assert due([{"id": "x", "day": "2020-01-01", "status": "ready"}], slots, now) is None   # stale
    print("selftest ok")


ARGS = None


def main() -> int:
    global ARGS
    ap = argparse.ArgumentParser()
    ap.add_argument("--login", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ARGS = a = ap.parse_args()
    if a.selftest:
        selftest()
        return 0
    HOME.mkdir(parents=True, exist_ok=True)
    lock = open(HOME / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0
    if a.login:
        return 0 if login_flow() else 1
    if not MARK.exists():
        return 0                                       # not logged in yet: nothing to do (run --login)
    slots = load_config()["news"]["post_slots_local"]
    if not a.dry_run and not due(read_json(QUEUE, []), slots, datetime.now()):
        try:                                           # nothing due on the local copy: fetch today's items first
            mv.wait_for_network(2)
            mv.git("pull", "-q", "--rebase", "--autostash")
        except Exception as e:
            mv.log(f"social pull failed: {str(e)[:150]}")
    queue = read_json(QUEUE, [])
    item = (min((q for q in queue if q["status"] == "ready"), key=lambda q: q["id"], default=None)
            if a.dry_run else due(queue, slots, datetime.now()))
    if not item:
        return 0
    mv.log(f"posting {item['id']} to X: {item['headline'][:70]}")
    ok = post_x(item, a.dry_run)
    if a.dry_run:
        return 0 if ok else 1
    item["tries"] = item.get("tries", 0) + (0 if ok else 1)
    if ok:
        item.update(status="posted", posted_local=datetime.now().isoformat(timespec="minutes"))
    elif item["tries"] >= 3:
        item["status"] = "failed"
        mv.notify("X post failed 3 times - open the log")
    write_json(QUEUE, queue)
    try:
        mv.commit_push(QUEUE, f"x post {item['id']}: {item['status']}")
    except Exception as e:
        mv.log(f"queue commit failed (retries next run): {str(e)[:150]}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
