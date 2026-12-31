"""Mac side of the weekly video pins: runs by itself after you log in to your Mac
(launchd agent, see scripts/install_mac_uploader.sh), then once an hour while the
Mac is on. It does nothing unless a week has passed since the last upload.

  1. git pull, read data/state/videos.json, take the "ready" videos whose files are
     live on the site
  2. write a Pinterest bulk .csv: one row per video, publish dates spread over the
     coming week (2 a day by default)
  3. open Chrome with its own Pinterest profile (you log in there once; your
     password is never stored by this script), upload the .csv on
     Settings > Create Pins in bulk
  4. mark them uploaded, commit + push, show a Mac notification

  .venv/bin/python scripts/mac_video_upload.py            # normal (respects the weekly gap)
  .venv/bin/python scripts/mac_video_upload.py --force    # upload now
  .venv/bin/python scripts/mac_video_upload.py --dry-run  # write the .csv only
  .venv/bin/python scripts/mac_video_upload.py --login    # open the login window by hand (normally automatic)
  .venv/bin/python scripts/mac_video_upload.py --analytics  # impressions (daily) + search trends (weekly) now
"""
from __future__ import annotations

import argparse
import csv
import fcntl
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from common import POSTED_FILE, load_config, read_json, write_json  # noqa: E402

HOME = Path.home() / "Library" / "Application Support" / "EasyProteinVideoUploader"
PROFILE = HOME / "chrome-profile"
STATE = HOME / "state.json"
VIDEOS_FILE = ROOT / "data" / "state" / "videos.json"
UPLOAD_PAGE = "https://www.pinterest.com/settings/bulk-create-pins/"
ANALYTICS_PAGE = ("https://analytics.pinterest.com/overview/?aggregation=last30d&include_curated=created"
                  "&pin_metric=IMPRESSION&primary_metric=IMPRESSION")
IMPRESSIONS_FILE = ROOT / "data" / "state" / "impressions.json"
SEARCH_TRENDS_FILE = ROOT / "data" / "state" / "search_trends.json"
PIN_TRENDS_PAGE = "https://trends.pinterest.com/search/?country=US&keywordsToInclude=protein&trendsPreset=1"
GOOGLE_TRENDS_PAGE = "https://trends.google.com/trends/explore?date=today%201-m&geo=US&q=high%20protein"


def log(msg: str) -> None:
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}", flush=True)


def notify(msg: str) -> None:
    subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "Easy Protein Kitchen"'],
                   check=False)


def git(*args: str) -> str:
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True,
                          check=True).stdout


def wait_for_network(minutes: int = 15) -> bool:
    for _ in range(minutes * 2):
        try:
            requests.head("https://github.com", timeout=10)
            return True
        except requests.RequestException:
            time.sleep(30)
    return False


def schedule(n: int, times: list[str], now: datetime) -> list[datetime]:
    """Next n publish slots at the given UTC times, starting at least 2 hours from now."""
    out, day = [], now.date()
    while len(out) < n:
        for t in sorted(times):
            hh, mm = map(int, t.split(":"))
            when = datetime(day.year, day.month, day.day, hh, mm, tzinfo=timezone.utc)
            if when >= now + timedelta(hours=2) and len(out) < n:
                out.append(when)
        day += timedelta(days=1)
    return out


def open_browser(p, visible: bool = True):
    PROFILE.mkdir(parents=True, exist_ok=True)
    return p.chromium.launch_persistent_context(
        str(PROFILE), channel="chrome", headless=False, viewport={"width": 1280, "height": 900},
        args=[] if visible else ["--window-position=-2000,0"])


def upload(csv_path: Path) -> tuple[bool, str]:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        ctx = open_browser(p)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(UPLOAD_PAGE, wait_until="domcontentloaded", timeout=90_000)
        page.wait_for_timeout(6000)
        if "login" in page.url or page.locator("input[type=file]").count() == 0:
            ctx.close()
            return False, "LOGIN"
        inputs = page.locator("input[type=file]")
        target = inputs.first
        for i in range(inputs.count()):
            if "csv" in (inputs.nth(i).get_attribute("accept") or ""):
                target = inputs.nth(i)
                break
        target.set_input_files(str(csv_path))
        text = ""
        for _ in range(30):                        # the confirmation can take over a minute
            page.wait_for_timeout(3000)
            text = page.inner_text("body")
            if UPLOAD_OK.search(text) or UPLOAD_BAD.search(text):
                break
        shot = HOME / f"upload-{datetime.now():%Y%m%d-%H%M}.png"
        page.screenshot(path=str(shot))
        ctx.close()
    return upload_result(text, str(shot))


UPLOAD_OK = re.compile(r"upload successful", re.I)                       # Pinterest's confirmation dialog
UPLOAD_BAD = re.compile(r"upload failed|upload unsuccessful|something went wrong|couldn.t upload", re.I)


def upload_result(text: str, shot: str) -> tuple[bool, str]:
    """No message at all counts as uploaded: on 2026-12-29 the first upload had worked without one,
    the retry an hour later published both videos twice, and repeats can get the account flagged as spam."""
    if UPLOAD_OK.search(text):
        return True, f"Pinterest: upload successful ({shot})"
    if UPLOAD_BAD.search(text):
        return False, f"Pinterest reported an upload error, see {shot}"
    return True, f"no confirmation seen, counted as uploaded and not sent again: check the profile ({shot})"


def parse_export(text: str) -> dict:
    """Pinterest analytics 'Export' CSV -> {"daily": {date: n}, "boards": {...}, "pins": {...}}.
    Sections are separated by blank lines; we keep the three we need."""
    out: dict = {"daily": {}, "boards": {}, "pins": {}}
    for block in text.replace("\r", "").split("\n\n"):
        rows = list(csv.reader(block.strip().splitlines()))
        if not rows:
            continue
        head = rows[0]
        if head[:2] == ["Date", "Impressions"]:
            out["daily"] = {r[0]: int(r[1]) for r in rows[1:] if len(r) == 2 and r[1].isdigit()}
        elif head[0].startswith(("Top Boards", "Top Pins")) and len(rows) > 2:
            cols = rows[1]
            key = "boards" if head[0].startswith("Top Boards") else "pins"
            for r in rows[2:]:
                if len(r) == len(cols) and r[0].startswith("http"):
                    rec = dict(zip(cols, r))
                    out[key][r[0]] = {k: int(v) for k, v in rec.items() if v.isdigit()}
    return out


def commit_push(f: Path, msg: str) -> None:
    git("add", str(f))
    if git("diff", "--cached", "--name-only").strip():
        git("-c", "user.name=subuwithasuu", "-c", "user.email=subuwithasuu@users.noreply.github.com",
            "commit", "-q", "-m", msg)
        try:
            git("pull", "-q", "--rebase", "--autostash")
            git("push", "-q")
        except subprocess.CalledProcessError:
            subprocess.run(["git", "-C", str(ROOT), "rebase", "--abort"], capture_output=True)
            raise                                       # the commit stays local; the next pull retries it


def pct(v: str) -> int | None:
    v = v.strip().strip('"').replace(",", "").replace("%", "").replace("+", "")
    return int(v) if v.lstrip("-").isdigit() else None


def parse_pin_trends(text: str) -> list[dict]:
    """Pinterest Trends 'Export' CSV -> [{kw, volume, weekly, monthly, yearly}] (top monthly, 'protein')."""
    rows = list(csv.reader(text.splitlines()))
    i = next((n for n, r in enumerate(rows) if r[:2] == ["Rank", "Trend"]), None)
    if i is None:
        return []
    return [{"kw": r[1], "volume": pct(r[2]), "weekly": pct(r[3]), "monthly": pct(r[4]), "yearly": pct(r[5])}
            for r in rows[i + 1:] if len(r) > 5 and r[0].isdigit()]


def parse_google_queries(text: str) -> dict:
    """Google Trends related-queries CSV -> {"top": [[q, n]], "rising": [[q, "+130%"]]}."""
    out, cur = {"top": [], "rising": []}, None
    for r in csv.reader(text.splitlines()):
        if r in (["TOP"], ["RISING"]):
            cur = r[0].lower()
        elif cur and len(r) == 2 and r[0]:
            out[cur].append([r[0], r[1]])
    return out


def read_trends() -> str:
    """Once a week: Pinterest Trends (top 'protein' searches, with weekly/monthly/yearly change)
    and Google Trends (top + rising 'high protein' searches, last month, US) -> search_trends.json.
    trends.py, gen_recipes.py and roundups.py read it on GitHub."""
    from playwright.sync_api import sync_playwright
    res: dict = {"updated": datetime.now(timezone.utc).isoformat()}
    with sync_playwright() as p:
        ctx = open_browser(p, visible=False)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(PIN_TRENDS_PAGE, wait_until="domcontentloaded", timeout=90_000)
            page.wait_for_timeout(8000)
            with page.expect_download(timeout=60_000) as d:
                page.get_by_role("button", name="Export").first.click()
            res["pinterest"] = parse_pin_trends(Path(d.value.path()).read_text(encoding="utf-8-sig"))
            try:                                       # Google sometimes rate-limits: keep Pinterest anyway
                page.goto(GOOGLE_TRENDS_PAGE, wait_until="domcontentloaded", timeout=90_000)
                page.wait_for_timeout(9000)
                with page.expect_download(timeout=60_000) as d:
                    page.locator("button.widget-actions-item.export").last.click()
                res["google"] = parse_google_queries(Path(d.value.path()).read_text(encoding="utf-8-sig"))
            except Exception as e:
                log(f"google trends: {str(e)[:120]}")
        finally:
            ctx.close()
    if not res.get("pinterest"):
        return "pinterest trends export was empty"
    write_json(SEARCH_TRENDS_FILE, res)
    commit_push(SEARCH_TRENDS_FILE, "search trends")
    return (f"{len(res['pinterest'])} pinterest keywords, "
            f"{len(res.get('google', {}).get('rising', []))} google rising")


def read_analytics() -> str:
    """Once a day: download Pinterest's own analytics export (last 30 days) and commit
    data/state/impressions.json. Read-only: opens one page, clicks Export."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        ctx = open_browser(p, visible=False)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(ANALYTICS_PAGE, wait_until="domcontentloaded", timeout=90_000)
            page.wait_for_timeout(8000)
            if "login" in page.url:
                return "LOGIN"
            with page.expect_download(timeout=60_000) as d:
                page.get_by_role("button", name="Export").first.click()
            path = HOME / "analytics-latest.csv"
            d.value.save_as(str(path))
            data = parse_export(path.read_text(encoding="utf-8-sig"))
            old = read_json(IMPRESSIONS_FILE, {})
        finally:
            ctx.close()
    if not data["daily"]:
        return "export had no daily rows"
    # Pinterest pin id -> our pin_id (the ?pin= in the pin's link), each pin looked up once.
    # Plain logged-out HTTP, no browser: Pinterest counts impressions in its page JS, so a
    # browser visit would add fake views (it did on 2026-12-10, see self_views).
    pin_map = old.get("pin_map", {})
    for url in [u for u in data["pins"] if u not in pin_map][:25]:
        try:
            html = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30).text
        except requests.RequestException as e:
            log(f"pin lookup {url}: {str(e)[:80]}")
            continue
        ids = set(re.findall(r'(?:easyproteinkitchen\.online|subuwithasuu\.github\.io)[^"\s<>]*?[?&](?:amp;)?pin=([A-Za-z0-9_-]+)', html))
        if len(ids) == 1:
            pin_map[url] = ids.pop()
        else:
            log(f"pin lookup {url}: {len(ids)} ids found")
    sv = old.get("self_views", {})
    daily = {**old.get("daily", {}), **{d: max(0, n - sv.get("daily", {}).get(d, 0)) for d, n in data["daily"].items()}}
    write_json(IMPRESSIONS_FILE, {"updated": datetime.now(timezone.utc).isoformat(), "daily": daily,
                                  "boards_30d": data["boards"], "pins_30d": data["pins"], "pin_map": pin_map,
                                  **({"self_views": sv} if sv else {})})
    commit_push(IMPRESSIONS_FILE, "pinterest impressions")
    last7 = sorted(daily.items())[-7:]
    return "impressions last 7 days: " + ", ".join(f"{d[5:]}={n}" for d, n in last7)


def kick_workflows() -> None:
    """Backup timer: GitHub sometimes skips scheduled runs for hours. While the Mac is on,
    start the posting job if it hasn't run for 90 min, and the recipe job after 14 h."""
    repo = "subuwithasuu/subuwithasuu.github.io"
    for wf, max_age in (("post.yml", timedelta(minutes=90)), ("content.yml", timedelta(hours=14)),
                        ("health.yml", timedelta(hours=8))):
        try:
            out = subprocess.run(["gh", "run", "list", "--repo", repo, "--workflow", wf, "-L", "1",
                                  "--json", "createdAt"], capture_output=True, text=True, timeout=60)
            runs = __import__("json").loads(out.stdout or "[]")
            last = datetime.fromisoformat(runs[0]["createdAt"].replace("Z", "+00:00")) if runs else None
            if last is None or datetime.now(timezone.utc) - last > max_age:
                r = subprocess.run(["gh", "workflow", "run", wf, "--repo", repo], capture_output=True, text=True, timeout=60)
                log(f"backup timer: started {wf}" if r.returncode == 0 else f"backup timer {wf} failed: {r.stderr.strip()[:200]}")
        except Exception as e:                         # never let this block the video upload
            log(f"backup timer {wf}: {e}")


def report_status(login: str) -> None:
    """Tell the GitHub health check whether the helper is logged in to Pinterest.
    Only pushes when the state changes, so the repo isn't spammed."""
    f = ROOT / "data" / "state" / "mac_status.json"
    old = read_json(f, {})
    if old.get("pinterest_login") == login:
        return
    write_json(f, {"pinterest_login": login, "updated": datetime.now(timezone.utc).isoformat()})
    try:
        git("add", str(f))
        git("-c", "user.name=subuwithasuu", "-c", "user.email=subuwithasuu@users.noreply.github.com",
            "commit", "-q", "-m", f"mac helper: pinterest {login}")
        git("pull", "-q", "--rebase", "--autostash")
        git("push", "-q")
    except subprocess.CalledProcessError as e:
        log(f"status push failed: {e.stderr}")


def login_flow() -> bool:
    """Open the helper's Chrome at Pinterest's login page and wait (up to 30 min)
    until you have logged in; the window then closes by itself."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        ctx = open_browser(p)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://www.pinterest.com/login/")
        page.bring_to_front()
        log("waiting for Pinterest login in the helper window")
        ok = False
        for _ in range(900):
            time.sleep(2)
            try:
                cookies = ctx.cookies()
            except Exception:                          # window was closed
                break
            if any(c["name"] == "_auth" and c["value"] == "1" for c in cookies):
                ok = True
                time.sleep(3)
                break
        try:
            ctx.close()
        except Exception:
            pass
    log("logged in" if ok else "login not finished")
    return ok


def eclipse_count() -> int:
    """Eclipse videos per day: every new video pin is Eclipse now (owner's order 2026-12-18): 2, or 4 when they beat the old plain ones."""
    from learn import load, weight
    return 4 if weight(load(), "style", "eclipse") > 1.15 else 2


def make_eclipse(cfg: dict, state: dict, now: datetime, force: bool = False) -> None:
    """Once a day: render Eclipse-style videos (scripts/mac_eclipse.py), host them, queue them as ready."""
    today = f"{now:%F}"
    if state.get("last_eclipse") == today and not force:
        return
    import mac_eclipse
    git("pull", "-q", "--rebase", "--autostash")
    made = mac_eclipse.run(cfg, eclipse_count(), now.date())
    state["last_eclipse"] = today                      # one try a day, even if a render failed
    write_json(STATE, state)
    if not made:
        return
    repo = "subuwithasuu/subuwithasuu.github.io"
    files = [m.pop("path") for m in made]
    subprocess.run(["gh", "release", "upload", "videos", *files, "--clobber", "--repo", repo],
                   check=True, capture_output=True, text=True, timeout=1200)
    pool = read_json(VIDEOS_FILE, [])
    pool.extend(made)
    write_json(VIDEOS_FILE, pool)
    commit_push(VIDEOS_FILE, f"eclipse videos {today}: {len(made)}")
    subprocess.run(["gh", "workflow", "run", "pages.yml", "--repo", repo], capture_output=True, timeout=60)
    for f in files:
        Path(f).unlink(missing_ok=True)
    log(f"eclipse: {len(made)} videos hosted: " + ", ".join(m["id"] for m in made))


LOCK = None
ARGS = None


def _main() -> int:
    global LOCK, ARGS
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--login", action="store_true")
    ap.add_argument("--analytics", action="store_true")
    a = ap.parse_args()
    ARGS = a
    HOME.mkdir(parents=True, exist_ok=True)
    lock = open(HOME / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0                                        # another run is busy
    LOCK = lock                                         # global: held until the process ends

    if a.login:
        return 0 if login_flow() else 1

    if not a.dry_run:
        if not wait_for_network():                     # just woke: Wi-Fi is often not up yet
            log("no network")
            return 1
        kick_workflows()
    cfg = load_config()
    vb = cfg["video_batch"]
    state = read_json(STATE, {})
    now = datetime.now(timezone.utc)
    if not a.dry_run and (a.analytics or state.get("last_analytics") != f"{now:%F}"):
        try:
            try:
                git("pull", "-q", "--rebase", "--autostash")
            except subprocess.CalledProcessError as e:   # first pull after wake often fails: log why, retry once
                log(f"analytics pull retry: {e.stderr.strip()[:300]}")
                time.sleep(60)
                git("pull", "-q", "--rebase", "--autostash")
            info = read_analytics()
            log(f"analytics: {info}")
            if info != "LOGIN":
                state["last_analytics"] = f"{now:%F}"
                write_json(STATE, state)
        except Exception as e:                         # never block the video upload
            log(f"analytics failed: {e} {getattr(e, 'stderr', '') or ''}".strip())
        last_t = state.get("last_trends")
        if a.analytics or not last_t or now - datetime.fromisoformat(last_t) > timedelta(days=7):
            try:
                log(f"trends: {read_trends()}")
                state["last_trends"] = now.isoformat()
                write_json(STATE, state)
            except Exception as e:
                log(f"trends failed: {e}")
        if a.analytics:
            return 0
    last = state.get("last_upload")
    if last and not (a.force or a.dry_run) and now - datetime.fromisoformat(last) < timedelta(days=vb["upload_every_days"]):
        return 0                                        # uploaded this week already
    if not wait_for_network():
        log("no network")
        return 1
    try:
        git("pull", "-q", "--rebase", "--autostash")
    except subprocess.CalledProcessError as e:
        log(f"git pull failed: {e.stderr}")
        return 1

    pool = read_json(VIDEOS_FILE, [])
    base = cfg["site"]["base_url"]
    ready = []
    for v in pool:
        if v["status"] != "ready":
            continue
        try:
            ok = requests.head(f"{base}/videos/{v['file']}", timeout=20, allow_redirects=True).status_code == 200
        except requests.RequestException:
            ok = False
        if ok:
            ready.append(v)
        else:
            log(f"not live yet: {v['file']}")
    ready = ready[:min(200, vb["per_week"] * 2)]
    if not ready:
        log("no ready videos")
        return 0

    slots = schedule(len(ready), vb["post_times_utc"], now)
    csv_path = HOME / f"video-pins-{now:%Y%m%d}.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Title", "Media URL", "Pinterest board", "Thumbnail", "Description", "Link",
                    "Publish date", "Keywords"])
        for v, when in zip(ready, slots):
            w.writerow([v["title"], f"{base}/videos/{v['file']}", v["board"], "00:01", v["description"],
                        v["link"], when.strftime("%Y-%m-%dT%H:%M:%S"), v["keywords"]])
    log(f"{len(ready)} videos -> {csv_path}")
    if a.dry_run:
        return 0

    ok, info = upload(csv_path)
    if info == "LOGIN":
        # Pinterest logged the helper out: open the login window by itself (at most
        # every 12 hours, so an ignored window doesn't keep popping up).
        last_ask = state.get("last_login_prompt")
        if last_ask and now - datetime.fromisoformat(last_ask) < timedelta(hours=12) and not a.force:
            return 2
        state["last_login_prompt"] = now.isoformat()
        write_json(STATE, state)
        notify("Pinterest logged out the video helper. Please log in in the window that just opened.")
        report_status("logged_out")
        if not login_flow():
            return 2
        ok, info = upload(csv_path)
        if info == "LOGIN":
            return 2
    log(info)
    if not ok:
        notify("Video pin upload had a problem. Open the uploader log.")
        return 1

    report_status("ok")
    stamp = now.isoformat()
    posted = read_json(POSTED_FILE, [])
    ids = {v["id"]: when for v, when in zip(ready, slots)}
    for v in pool:
        if v["id"] in ids:
            v.update(status="uploaded", uploaded_at=stamp, publish_at=ids[v["id"]].isoformat())
            posted.append({"pin_id": v["id"], "via": "csv", "kind": "video", "slug": v["slug"],
                           "board": v["board"], "title": v["title"], "link": v["link"],
                           "variant": v.get("variant"), "posted_at": ids[v["id"]].isoformat(),
                           "style": v.get("style"), "hook_type": v.get("hook_type")})
    write_json(VIDEOS_FILE, pool)
    write_json(POSTED_FILE, posted)
    state["last_upload"] = stamp
    write_json(STATE, state)
    try:
        git("add", "data/state/videos.json", "data/state/posted.json")
        git("-c", "user.name=subuwithasuu", "-c", "user.email=subuwithasuu@users.noreply.github.com",
            "commit", "-q", "-m", f"video pins uploaded {now:%F}")
        git("pull", "-q", "--rebase")
        git("push", "-q")
    except subprocess.CalledProcessError as e:
        log(f"git push failed (will retry next run): {e.stderr}")
    notify(f"{len(ready)} video pins scheduled on Pinterest for the coming week.")
    return 0


def main() -> int:
    """The weekly upload first (that is what must happen inside the Mac's on-hours), then once a day
    the Eclipse videos (slow: renders and cut-outs), so a long render never delays the upload."""
    rc = _main()
    a = ARGS
    if LOCK is not None and a and rc in (0, None) and not (a.dry_run or a.analytics or a.login):
        try:
            make_eclipse(load_config(), read_json(STATE, {}), datetime.now(timezone.utc), force=a.force)
        except Exception as e:                         # never fail the run because of this
            log(f"eclipse failed: {e}")
    return rc


if __name__ == "__main__" and sys.argv[1:] == ["--selftest"]:
    t = parse_export("Date,Impressions\n2026-12-01,\n2026-12-02,5\n\nTop Pins x\n"
                     "Pinterest Link,Content Type,Impressions\nhttps://p/1,Organic,7\n")
    assert t["daily"] == {"2026-12-02": 5} and t["pins"]["https://p/1"] == {"Impressions": 7}, t
    pt = parse_pin_trends('x\nRank,Trend,Normalised volume,Weekly change,Monthly change,Yearly change,2026-09-13\n'
                          '1,high protein meals,100,"60%","-20%","1,000%+",100\n')
    assert pt == [{"kw": "high protein meals", "volume": 100, "weekly": 60, "monthly": -20, "yearly": 1000}], pt
    gq = parse_google_queries("Category\n\nTOP\nhigh protein foods,100\n\nRISING\nprotein soup,+50%\n")
    assert gq == {"top": [["high protein foods", "100"]], "rising": [["protein soup", "+50%"]]}, gq
    print("selftest ok")
    sys.exit(0)

if __name__ == "__main__":
    sys.exit(main())
