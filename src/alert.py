"""Email the owner about health problems - no Claude needed.

Runs right after health.py on GitHub (health.yml). Sends ONE email only when
something needs the owner:
  - issues with who="you" (a login, a key, a decision)
  - "auto" issues that are still there 24 hours after first seen (the system
    normally recovers by itself; if it hasn't, a human should look)
At most one email per issue per day. Also opens/updates a GitHub issue
"Health alert" as a backup notice, and closes it when everything is fine again.

Email: Gmail SMTP with an app password. Secrets SMTP_USER (the Gmail address,
also the recipient unless ALERT_TO is set) and SMTP_PASSWORD (16-letter app
password from myaccount.google.com/apppasswords). Without them: issue only.
"""
from __future__ import annotations

import os
import smtplib
import subprocess
import sys
from datetime import datetime, timedelta
from email.message import EmailMessage

from common import STATE_DIR, log, now_utc, read_json, write_json

HEALTH_FILE = STATE_DIR / "health.json"
ALERTS_FILE = STATE_DIR / "alerts.json"      # {"first_seen": {id: iso}, "emailed": {id: iso}}
ISSUE_TITLE = "Health alert: Easy Protein Kitchen needs you"


def send_email(subject: str, body: str) -> bool:
    user, pw = os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASSWORD")
    if not user or not pw:
        log("alert: SMTP_USER/SMTP_PASSWORD not set - GitHub issue only")
        return False
    msg = EmailMessage()
    msg["Subject"], msg["From"] = subject, user
    msg["To"] = os.environ.get("ALERT_TO") or user
    msg.set_content(body)
    try:
        with smtplib.SMTP_SSL(os.environ.get("SMTP_HOST", "smtp.gmail.com"), 465, timeout=30) as s:
            s.login(user, pw.replace(" ", ""))
            s.send_message(msg)
        log("alert: email sent")
        return True
    except Exception as e:
        log(f"alert: email failed: {e}")
        return False


def gh(*args: str) -> str:
    r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=60)
    return r.stdout.strip()


def sync_issue(body: str | None) -> None:
    """Open/update the backup GitHub issue, or close it when all is well."""
    if not os.environ.get("GH_TOKEN"):
        return
    num = gh("issue", "list", "--state", "open", "--search", f'in:title "{ISSUE_TITLE}"',
             "--json", "number", "-q", ".[0].number")
    if body is None:
        if num:
            gh("issue", "close", num, "--comment", "All checks are green again.")
        return
    if num:
        gh("issue", "comment", num, "--body", body)
    else:
        gh("issue", "create", "--title", ISSUE_TITLE, "--body", body)


def main() -> int:
    health = read_json(HEALTH_FILE, {})
    state = read_json(ALERTS_FILE, {"first_seen": {}, "emailed": {}})
    now = now_utc()
    issues = health.get("issues", [])
    ids = {i["id"] for i in issues}
    # forget problems that went away
    state["first_seen"] = {k: v for k, v in state["first_seen"].items() if k in ids}
    state["emailed"] = {k: v for k, v in state["emailed"].items() if k in ids}
    for i in issues:
        state["first_seen"].setdefault(i["id"], now.isoformat())

    def needs_owner(i: dict) -> bool:
        if i["who"] == "you":
            return True
        return now - datetime.fromisoformat(state["first_seen"][i["id"]]) > timedelta(hours=24)

    due = [i for i in issues if needs_owner(i) and
           (i["id"] not in state["emailed"] or
            now - datetime.fromisoformat(state["emailed"][i["id"]]) > timedelta(hours=24))]
    if not issues:
        sync_issue(None)
    if due:
        lines = ["Something in the Pinterest autopilot needs you.", ""]
        for n, i in enumerate(due, 1):
            what = "WHAT TO DO" if i["who"] == "you" else \
                "This did not fix itself within 24 hours. When you have Claude available, say: " \
                f"\"Fix the Pinterest health issue: {i['title']}\". Details for Claude"
            lines += [f"{n}. {i['title']}", f"   Details: {i['detail']}", f"   {what}: {i['fix']}", ""]
        lines += ["Everything else keeps running. You get at most one email per problem per day.",
                  "Website: https://easyproteinkitchen.online"]
        body = "\n".join(lines)
        send_email(f"[Easy Protein Kitchen] Action needed: {due[0]['title']}", body)
        sync_issue(body)
        for i in due:
            state["emailed"][i["id"]] = now.isoformat()
    write_json(ALERTS_FILE, state)
    log(f"alert: {len(issues)} issue(s), {len(due)} emailed")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--test":
        ok = send_email("[Easy Protein Kitchen] TEST: alerts now work without Claude",
                        "This is a test. From now on GitHub checks everything every 6 hours and "
                        "emails you only when something needs you. No Claude needed.")
        sys.exit(0 if ok else 1)
    sys.exit(main())
