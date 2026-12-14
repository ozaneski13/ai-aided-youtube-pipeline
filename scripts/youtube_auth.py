"""One-time YouTube sign-in per channel, run by the owner by hand (never by the pipeline): turns the OAuth client file into a
token the uploader can refresh on its own. No third-party packages.

Usage (by hand, once per channel): python scripts/youtube_auth.py <channel key>
  The key is the channel's "key" in the series file (youtube.channels), e.g. main or tr.
  1. reads secrets/youtube/client_secret.json (a "Desktop app" OAuth client downloaded from Google Cloud; one client
     serves every channel)
  2. prints a Google sign-in link; open it, choose the Google account and then that key's channel, allow access
  3. Google sends the browser back to http://127.0.0.1:<port>/ on this PC; the token is written to
     secrets/youtube/token_<key>.json. Nothing is printed of the token.
Scope: youtube.force-ssl (upload, cover, playlist and description updates). The OAuth consent screen should be
"In production" (or the account a test user): tokens of a project left in "Testing" stop working after 7 days.
--analytics: a second, read-only sign-in for the morning report's YouTube Analytics (scope yt-analytics.readonly),
written to secrets/youtube/token_<key>_analytics.json; the upload token is not touched. The Google Cloud project needs
the "YouTube Analytics API" enabled.
"""
import argparse
import base64
import hashlib
import http.server
import json
import re
import secrets
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import analytics  # noqa: E402
from upload import SCOPES, TOKEN_URI, secrets_dir, token_path  # noqa: E402


def sign_in_for(channel, for_analytics):
    """(scopes, token file) of a sign-in: the uploader's, or with --analytics the read-only analytics one."""
    if for_analytics:
        return [analytics.SCOPE], analytics.token_path(channel)
    return SCOPES, token_path(channel)


def main(argv=None):
    ap = argparse.ArgumentParser(description="sign in one YouTube channel")
    ap.add_argument("channel", help="the channel's key in the series file (youtube.channels), e.g. main or tr")
    ap.add_argument("--analytics", action="store_true", help="the read-only YouTube Analytics sign-in instead")
    args = ap.parse_args(argv)
    scopes, out = sign_in_for(args.channel, args.analytics)
    if not re.fullmatch(r"[a-z0-9_-]+", args.channel):
        raise SystemExit("channel key %r: use lower-case letters, digits, - or _" % args.channel)
    client = json.loads((secrets_dir() / "client_secret.json").read_text(encoding="utf-8"))["installed"]
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    got = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            got.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"Done. You can close this tab.")

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    redirect = "http://127.0.0.1:%d/" % server.server_port
    url = client["auth_uri"] + "?" + urllib.parse.urlencode(dict(
        client_id=client["client_id"], redirect_uri=redirect, response_type="code", scope=" ".join(scopes),
        access_type="offline", prompt="consent", state=state, code_challenge=challenge, code_challenge_method="S256"))
    print("Channel %s%s. Open this link in your browser, choose that channel and allow access:\n\n%s\n\n"
          "Waiting for Google to send the browser back..." % (args.channel, " (YouTube Analytics, read only)" if args.analytics else "", url), flush=True)
    while "code" not in got and "error" not in got:
        server.handle_request()
    if got.get("state") != state or "code" not in got:
        raise SystemExit("sign-in did not finish: %s" % got.get("error", "state mismatch"))
    body = urllib.parse.urlencode(dict(code=got["code"], client_id=client["client_id"], client_secret=client["client_secret"],
                                       redirect_uri=redirect, grant_type="authorization_code", code_verifier=verifier)).encode()
    with urllib.request.urlopen(urllib.request.Request(TOKEN_URI, data=body, method="POST"), timeout=60) as r:
        tok = json.loads(r.read())
    if "refresh_token" not in tok:
        raise SystemExit("Google gave no refresh token; remove the app's access in the Google account and run this again")
    out.write_text(json.dumps(dict(refresh_token=tok["refresh_token"], access_token=tok["access_token"],
                                   expires_at=time.time() + tok["expires_in"], scope=tok.get("scope")), indent=1), encoding="utf-8")
    print("Token written to %s" % out)


if __name__ == "__main__":
    main()
