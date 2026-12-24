"""Prepare the next N days of X posts for scheduling in x.com's own scheduler (free, posts go out with the Mac off).

  .venv/bin/python scripts/prep_schedule.py --days 14

Takes the ready items of data/state/news_queue.json that are not scheduled yet, gives each a slot (Mac local time,
two a day 8 h apart: 21:00 = 10:30 AM ET and 05:00 = 6:30 PM ET), renders each 3D video, compresses it under the
10 MB upload limit, and writes data/state/news_schedule.json. The post-news skill then enters each row in X's
scheduler and sets status=scheduled. Re-running only adds new items.
"""
from __future__ import annotations

import argparse
import subprocess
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


def compress(vid, out, details=()):
    """720p, small file, with original generated music + effects (src/sound.py; nothing copyrighted)."""
    import tempfile
    import sound
    dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                         "csv=p=0", str(vid)]).decode().strip() or 0)
    wav = Path(tempfile.mkdtemp()) / "a.wav"
    sound.write_wav(wav, sound.make(dur, sound.starts(list(details) or ['x'] * 5)))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(vid), "-i", str(wav), "-vf", "scale=720:-2",
                    "-c:v", "libx264", "-crf", "30", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
                    "-af", "aecho=0.8:0.6:60:0.25,loudnorm=I=-16:TP=-1.5", "-shortest", "-movflags", "+faststart", str(out)], check=True)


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
            print(f"skip {q['id']}: page not live yet / render failed")
            continue
        out = UPLOAD / f"{q['id']}.mp4"
        compress(vid, out, [x['detail'] for x in (q.get('page') or {}).get('parts') or []])
        text = f"{q['x_text']} 3D version: {ms.page_url(q)}"
        plan.append({"id": q["id"], "slot": f"{slot:%FT%H:%M}", "status": "planned", "video": str(out), "text": text,
                     "field": q["field"], "score": q.get("score")})
        write_json(SCHEDULE, plan)
        print(f"{slot:%a %d %b %H:%M}  {q['id']}  [{q['field']}]  {q['headline'][:70]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
