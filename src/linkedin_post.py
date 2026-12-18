"""Post the same stories as X to LinkedIn, on the same slots. Runs in GitHub Actions every 30 min.

A story is due when its slot in data/state/news_schedule.json has passed (slot is Mac time, IST = UTC+5:30), is
less than 6 h old, and has no `li` mark yet. Posts the infographic PNG (data/news/<id>.png) with li_text + the 3D link.
Secrets: LINKEDIN_TOKEN (60-day access token), LINKEDIN_AUTHOR (urn:li:person:...). Var LINKEDIN_EXPIRES (YYYY-MM-DD).
No token = quiet exit. Token expiring in <8 days or rejected (401) = exit 1 so GitHub e-mails the owner.
"""
from __future__ import annotations

import os
import re
import sys
from datetime import datetime, timedelta, timezone

import requests

from common import ROOT, STATE_DIR, log, read_json, write_json

API = "https://api.linkedin.com"
VERSION = os.environ.get("LINKEDIN_VERSION", "202506")
SCHEDULE = STATE_DIR / "news_schedule.json"
QUEUE = STATE_DIR / "news_queue.json"
IST = timedelta(hours=5, minutes=30)
RESERVED = re.compile(r"([\\|{}@\[\]()<>#*_~])")        # "little text" characters the Posts API treats as markup


def esc(text: str) -> str:
    return RESERVED.sub(r"\\\1", text)


def headers(token: str, **extra) -> dict:
    return {"Authorization": f"Bearer {token}", "LinkedIn-Version": VERSION, "X-Restli-Protocol-Version": "2.0.0", **extra}


def upload_image(token: str, author: str, path) -> str:
    r = requests.post(f"{API}/rest/images?action=initializeUpload", headers=headers(token),
                      json={"initializeUploadRequest": {"owner": author}}, timeout=30)
    r.raise_for_status()
    v = r.json()["value"]
    with open(path, "rb") as f:
        requests.put(v["uploadUrl"], data=f.read(), headers={"Authorization": f"Bearer {token}"}, timeout=60).raise_for_status()
    return v["image"]


def build_post(author: str, text: str, image_urn: str, title: str) -> dict:
    return {"author": author, "commentary": esc(text), "visibility": "PUBLIC",
            "distribution": {"feedDistribution": "MAIN_FEED", "targetEntities": [], "thirdPartyDistributionChannels": []},
            "content": {"media": {"title": title[:200], "id": image_urn}},
            "lifecycleState": "PUBLISHED", "isReshareDisabledByAuthor": False}


def due(plan: list[dict], now: datetime) -> list[dict]:
    out = []
    for r in plan:
        t = datetime.fromisoformat(r["slot"]) - IST
        t = t.replace(tzinfo=timezone.utc)
        if r.get("li") is None and r["status"] in ("scheduled", "posted") and timedelta(0) <= now - t < timedelta(hours=6):
            out.append(r)
    return out


def main() -> int:
    token, author = os.environ.get("LINKEDIN_TOKEN"), os.environ.get("LINKEDIN_AUTHOR")
    if not token or not author:
        log("linkedin: no token yet, idle")
        return 0
    exp = os.environ.get("LINKEDIN_EXPIRES")
    if exp and datetime.fromisoformat(exp).date() - datetime.now(timezone.utc).date() < timedelta(days=8):
        log(f"linkedin: TOKEN EXPIRES {exp}. Run: .venv/bin/python scripts/linkedin_auth.py (one Allow click)")
        expiring = True
    else:
        expiring = False
    plan, queue = read_json(SCHEDULE, []), {q["id"]: q for q in read_json(QUEUE, [])}
    now = datetime.now(timezone.utc)
    for r in due(plan, now):
        q = queue.get(r["id"])
        img = ROOT / q["image"] if q else None
        if not q or not img.exists():
            r["li"] = "skipped: no story or picture"
            continue
        try:
            urn = upload_image(token, author, img)
            text = f"{q['li_text']}\n\n3D version: {r['text'].split('3D version: ')[-1]}"
            resp = requests.post(f"{API}/rest/posts", headers=headers(token), json=build_post(author, text, urn, q["headline"]), timeout=30)
            if resp.status_code == 401:
                log("linkedin: token rejected (401). Re-run scripts/linkedin_auth.py")
                write_json(SCHEDULE, plan)
                return 1
            resp.raise_for_status()
            r["li"] = f"{now:%FT%H:%M}Z {resp.headers.get('x-restli-id', '')}"
            log(f"linkedin: posted {r['id']}")
        except requests.RequestException as e:
            log(f"linkedin: {r['id']} failed: {str(e)[:150]} {getattr(getattr(e, 'response', None), 'text', '')[:200]}")
            r["li_error"] = str(e)[:100]
    write_json(SCHEDULE, plan)
    return 1 if expiring else 0


def selftest() -> None:
    assert esc("a (b) #AI_x") == r"a \(b\) \#AI\_x"
    p = build_post("urn:li:person:1", "hi (x)", "urn:li:image:2", "T")
    assert p["commentary"] == r"hi \(x\)" and p["content"]["media"]["id"] == "urn:li:image:2"
    plan = [{"id": "a", "slot": "2026-12-18T21:00", "status": "scheduled"}, {"id": "b", "slot": "2026-12-18T21:00", "status": "scheduled", "li": "x"},
            {"id": "c", "slot": "2026-12-19T05:00", "status": "scheduled"}]
    now = datetime(2026, 12, 18, 15, 40, tzinfo=timezone.utc)   # 21:10 IST
    assert [r["id"] for r in due(plan, now)] == ["a"]
    print("linkedin selftest ok")


if __name__ == "__main__":
    selftest() if "--selftest" in sys.argv else sys.exit(main())
