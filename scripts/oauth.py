"""OAuth helpers shared by the feeds: .env credentials, the loopback sign-in, and token files.

Tokens live outside the vault, in ~/.config/wgd/<feed>.json (mode 600). Client secrets are
read from the environment or the vault's .env, which is kept out of git, and never printed.
"""

import base64
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

CONFIG = Path.home() / ".config/wgd"


def read_env(vault, *names):
    """The named settings from the environment, falling back to the vault's .env. Missing ones are None."""
    env = dict(os.environ)
    dotenv = Path(vault) / ".env"
    if dotenv.exists():
        for line in dotenv.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip().removeprefix("export "), v.strip().strip("'\""))
    return [env.get(n) or None for n in names]


def ignore_dotenv(vault):
    """Add .env to the vault's .gitignore if there is a .env. Returns True when .gitignore changed."""
    vault = Path(vault)
    if not (vault / ".env").exists():
        return False
    gitignore = vault / ".gitignore"
    lines = gitignore.read_text().splitlines() if gitignore.exists() else []
    if ".env" in lines:
        return False
    gitignore.write_text("\n".join(lines + [".env"]) + "\n")
    return True


def pkce_pair():
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def browser_code(auth_url, params, redirect, service):
    """Open the provider's consent page and wait on the loopback redirect. Returns the code."""
    state, got = secrets.token_urlsafe(16), {}

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self):
            got.update({k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()})
            self.send_response(200)
            self.end_headers()
            self.wfile.write(f"wgd: {service} is connected, you can close this tab.".encode())

        def log_message(self, *args):
            pass

    url = auth_url + "?" + urllib.parse.urlencode({**params, "redirect_uri": redirect, "state": state})
    print(f"Approve wgd in the browser. If it did not open, visit:\n{url}", file=sys.stderr, flush=True)
    subprocess.run(["open", url], capture_output=True)
    parsed = urllib.parse.urlparse(redirect)
    server = HTTPServer((parsed.hostname, parsed.port or 80), Callback)
    while "code" not in got and "error" not in got:
        server.handle_request()
    if got.get("state") != state or "code" not in got:
        raise SystemExit(f"{service} authorisation failed: {got.get('error', 'state mismatch')}")
    return got["code"]


def save_token(token_url, data, path):
    """Exchange a code or refresh token and store the result. Keeps the old refresh token if none came back."""
    req = urllib.request.Request(token_url, data=urllib.parse.urlencode(data).encode(), method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req) as r:
        tok = json.load(r)
    tok["obtained_at"] = int(time.time())
    if not tok.get("refresh_token") and data.get("refresh_token"):
        tok["refresh_token"] = data["refresh_token"]
    if not tok.get("scope") and path.exists():
        tok["scope"] = json.loads(path.read_text()).get("scope", "")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(tok, indent=2))
    os.chmod(path, 0o600)
    return tok


def load_token(path, service):
    if not path.exists():
        raise SystemExit(f"not connected to {service}: run with --auth first")
    return json.loads(path.read_text())


def fresh(tok):
    return time.time() < tok["obtained_at"] + tok.get("expires_in", 0) - 60


def refresh(token_url, path, service, **client):
    """A new access token from the stored refresh token. Asks for --auth when the provider refuses."""
    tok = load_token(path, service)
    try:
        return save_token(token_url, {"grant_type": "refresh_token", "refresh_token": tok.get("refresh_token", ""),
                                      **client}, path)["access_token"]
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{service} token refresh failed (HTTP {e.code}): run with --auth again")


def access_token(token_url, path, service, **client):
    tok = load_token(path, service)
    return tok["access_token"] if fresh(tok) else refresh(token_url, path, service, **client)
