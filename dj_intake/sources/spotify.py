"""Spotify playlists through the official Web API.

Since February 2026 this needs a developer app owned by a Premium account, and it
only reads playlists the signed-in user owns or collaborates on. Sign-in happens
once in the browser (PKCE, so no client secret); the refresh token is kept.
"""

import base64
import hashlib
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from . import Source

REDIRECT = "http://127.0.0.1:8888/callback"
SCOPES = "playlist-read-private playlist-read-collaborative"
TOKEN_FILE = Path(os.environ.get("APPDATA", Path.home())) / "DJ-Intake" / "spotify_token.json"
PLAYLIST_ID = re.compile(r"(?:open\.spotify\.com/(?:[\w-]+/)?playlist/|spotify:playlist:)([A-Za-z0-9]+)")


class Spotify(Source):
    name = "Spotify"

    def accepts(self, text: str) -> bool:
        return bool(PLAYLIST_ID.search(text))

    def tracks(self, text: str, values: dict) -> list[tuple[str, str]]:
        client = values.get("spotify_client", "").strip()
        if not client:
            raise ValueError("Spotify needs a client ID: create an app on developer.spotify.com first")
        token = _access_token(client)
        playlist = PLAYLIST_ID.search(text).group(1)
        url = f"https://api.spotify.com/v1/playlists/{playlist}/items?limit=50"
        found = []
        while url:
            page = _get(url, token)
            for entry in page.get("items", []):
                track = entry.get("item") or entry.get("track")
                if track and track.get("name"):
                    artists = ", ".join(a["name"] for a in track.get("artists", []))
                    found.append((artists, track["name"]))
            url = page.get("next")
        return found


def _get(url: str, token: str) -> dict:
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 403:
            raise ValueError("Spotify only shares playlists you own or collaborate on") from error
        raise


def _post_token(form: dict) -> dict:
    data = urllib.parse.urlencode(form).encode()
    with urllib.request.urlopen("https://accounts.spotify.com/api/token", data, timeout=30) as response:
        token = json.load(response)
    token["expires_at"] = time.time() + token.get("expires_in", 3600) - 60
    return token


def _access_token(client: str) -> str:
    saved = {}
    if TOKEN_FILE.exists():
        saved = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    if saved.get("client") == client:
        if saved.get("expires_at", 0) > time.time():
            return saved["access_token"]
        if saved.get("refresh_token"):
            try:
                token = _post_token({"grant_type": "refresh_token", "refresh_token": saved["refresh_token"],
                                     "client_id": client})
                token.setdefault("refresh_token", saved["refresh_token"])
                return _save(client, token)
            except urllib.error.HTTPError:
                pass  # refresh token revoked: sign in again
    return _save(client, _sign_in(client))


def _save(client: str, token: dict) -> str:
    token["client"] = client
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_text(json.dumps(token), encoding="utf-8")
    return token["access_token"]


def _sign_in(client: str) -> dict:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    query = urllib.parse.urlencode({
        "client_id": client, "response_type": "code", "redirect_uri": REDIRECT, "scope": SCOPES,
        "code_challenge_method": "S256", "code_challenge": challenge, "state": state,
    })
    result = {}

    class Callback(BaseHTTPRequestHandler):
        def do_GET(self):
            params = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if params.get("state", [""])[0] == state:
                result.update({k: v[0] for k, v in params.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<p>Signed in. You can close this tab.</p>")

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 8888), Callback)
    server.timeout = 180
    webbrowser.open(f"https://accounts.spotify.com/authorize?{query}")
    server.handle_request()
    server.server_close()
    if "code" not in result:
        raise ValueError(f"Spotify sign-in did not finish: {result.get('error', 'timed out')}")
    return _post_token({"grant_type": "authorization_code", "code": result["code"], "redirect_uri": REDIRECT,
                        "client_id": client, "code_verifier": verifier})
