"""One-time (and every ~55 days) LinkedIn sign-in. YOU run this in your own terminal:

  .venv/bin/python scripts/linkedin_auth.py

It asks for the app's Client ID, then the Client Secret (typed hidden, never shown or saved), opens LinkedIn so you click
Allow, then stores the access token and your member id straight into GitHub Secrets (token never printed).
LinkedIn app setup: redirect URL must be exactly  http://localhost:8765/callback
"""
from __future__ import annotations

import getpass
import secrets
import subprocess
import sys
import threading
import webbrowser
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

import requests

REPO = "subuwithasuu/subuwithasuu.github.io"
REDIRECT = "http://localhost:8765/callback"
got: dict = {}


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        q = parse_qs(urlparse(self.path).query)
        got.update({k: v[0] for k, v in q.items()})
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<h2>Done. You can close this tab and go back to the terminal.</h2>")

    def log_message(self, *a):
        pass


def gh(cmd: list[str], value: str) -> None:
    subprocess.run(["gh", *cmd, "--repo", REPO], input=value.encode(), check=True)


def main() -> int:
    cid = input("LinkedIn app Client ID: ").strip()
    secret = getpass.getpass("Client Secret (hidden): ").strip()
    state = secrets.token_urlsafe(12)
    url = "https://www.linkedin.com/oauth/v2/authorization?" + urlencode(
        {"response_type": "code", "client_id": cid, "redirect_uri": REDIRECT, "state": state,
         "scope": "openid profile w_member_social"})
    srv = HTTPServer(("127.0.0.1", 8765), H)
    threading.Thread(target=srv.handle_request, daemon=True).start()
    print("Opening LinkedIn. Click Allow there.")
    webbrowser.open(url)
    for _ in range(300):
        if got:
            break
        threading.Event().wait(1)
    if got.get("state") != state or "code" not in got:
        print("No valid answer from LinkedIn:", {k: v for k, v in got.items() if k != "code"})
        return 1
    r = requests.post("https://www.linkedin.com/oauth/v2/accessToken", data={
        "grant_type": "authorization_code", "code": got["code"], "redirect_uri": REDIRECT,
        "client_id": cid, "client_secret": secret}, timeout=30)
    if r.status_code != 200:
        print("Token request failed:", r.status_code, r.text[:200])
        return 1
    tok = r.json()
    me = requests.get("https://api.linkedin.com/v2/userinfo", headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=30).json()
    gh(["secret", "set", "LINKEDIN_TOKEN"], tok["access_token"])
    gh(["secret", "set", "LINKEDIN_AUTHOR"], f"urn:li:person:{me['sub']}")
    exp = date.today() + timedelta(seconds=int(tok.get("expires_in", 5183999)))
    gh(["variable", "set", "LINKEDIN_EXPIRES"], str(exp))
    print(f"Saved to GitHub for {me.get('name', 'your account')}. Token valid until {exp}. Re-run this before then.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
