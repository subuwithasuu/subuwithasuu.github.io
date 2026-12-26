"""Prepare the next N days of X posts for scheduling in x.com's own scheduler (free, posts go out with the Mac off).

  .venv/bin/python scripts/prep_schedule.py --days 14

Takes the ready items of data/state/news_queue.json that are not scheduled yet, gives each a slot (Mac local time,
one a day: 21:00 = 10:30 AM ET), renders each motion post with ../social-motion-studio (under the 10 MB upload limit;
the story JSON data/news/specs/<id>.json must exist, items without one are listed and skipped), and writes
data/state/news_schedule.json. The post-news skill then enters each row in X's scheduler and sets status=scheduled.
Re-running only adds new items.
"""
from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import mac_social as ms  # noqa: E402
from common import ROOT, read_json, write_json  # noqa: E402

SCHEDULE = ROOT / "data" / "state" / "news_schedule.json"
UPLOAD = ms.HOME / "upload"
SLOTS = ["21:00"]                   # owner 25 Dec 2026: one strong post a day (was 21:00 + 05:00)


def next_slots(n: int, taken: set[str], now: datetime) -> list[datetime]:
    out, day = [], now.date()
    while len(out) < n:
        for t in SLOTS:
            hh, mm = map(int, t.split(":"))
            d = datetime(day.year, day.month, day.day, hh, mm)
            if d > now + timedelta(minutes=45) and f"{d:%FT%H:%M}" not in taken:
                out.append(d)
        day += timedelta(days=1)
    return sorted(out)[:n]


def open_slots(plan, days: int, now: datetime) -> int:
    # only posts still ahead count: sent rows keep status "scheduled"
    ahead = sum(1 for p in plan if p["status"] in ("planned", "scheduled") and p["slot"] > f"{now:%FT%H:%M}")
    return days * len(SLOTS) - ahead


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=14)
    a = ap.parse_args()
    queue, plan = read_json(ms.QUEUE, []), read_json(SCHEDULE, [])
    done = {p["id"] for p in plan}
    items = sorted((q for q in queue if q["status"] == "ready" and q["id"] not in done), key=lambda q: q["id"])
    room = open_slots(plan, a.days, datetime.now())
    items = items[:max(room, 0)]
    slots = next_slots(len(items), {p["slot"] for p in plan}, datetime.now())
    UPLOAD.mkdir(parents=True, exist_ok=True)
    for q, slot in zip(items, slots):
        vid = ms.render_video(q)
        if not vid:
            print(f"skip {q['id']}: see the reason above")
            continue
        out = UPLOAD / f"{q['id']}.mp4"
        shutil.copyfile(vid, out)
        text = f"{q['x_text']} 3D version: {ms.page_url(q)}"
        plan.append({"id": q["id"], "slot": f"{slot:%FT%H:%M}", "status": "planned", "video": str(out), "text": text,
                     "field": q["field"], "score": q.get("score")})
        write_json(SCHEDULE, plan)
        print(f"{slot:%a %d %b %H:%M}  {q['id']}  [{q['field']}]  {q['headline'][:70]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
