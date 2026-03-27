#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Dict, List, Optional, Tuple


AUTH_URL = "https://www.strava.com/oauth/authorize"
TOKEN_URL = "https://www.strava.com/oauth/token"
UPLOAD_URL = "https://www.strava.com/api/v3/uploads"
TOKENS_PATH = Path(".strava_tokens.json")
CONFIG_PATH = Path(".strava_config.json")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Upload a FIT/GPX/TCX file to Strava.")
    parser.add_argument("file", help="Path to the activity file, for example ride.fit")
    parser.add_argument("--name", help="Optional activity title")
    parser.add_argument("--description", help="Optional activity description")
    parser.add_argument("--sport-type", help="Optional Strava sport_type override, for example Ride")
    parser.add_argument("--commute", action="store_true", help="Mark the activity as a commute")
    parser.add_argument("--trainer", action="store_true", help="Mark the activity as trainer/indoor")
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=1.5,
        help="Seconds between upload status checks. Default: 1.5",
    )
    return parser.parse_args()


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        return {}
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Invalid JSON in {CONFIG_PATH}") from exc


def config_path() -> Path:
    return CONFIG_PATH.resolve()


def tokens_path() -> Path:
    return TOKENS_PATH.resolve()


def require_setting(name: str, config: dict) -> str:
    env_value = os.environ.get(name)
    if env_value:
        return env_value

    config_key = name.lower()
    value = config.get(config_key)
    if value:
        return str(value)

    raise SystemExit(f"Missing setting: {name}. Set it in env or {CONFIG_PATH}.")


def redirect_uri() -> str:
    return "http://127.0.0.1:8765/exchange_token"


def request_json(
    url: str,
    *,
    method: str = "GET",
    data: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
) -> dict:
    req = urllib.request.Request(url, data=data, method=method)
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"HTTP {exc.code} for {url}\n{body}") from exc


def exchange_code_for_tokens(client_id: str, client_secret: str, code: str) -> dict:
    body = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "grant_type": "authorization_code",
        }
    ).encode("utf-8")
    return request_json(TOKEN_URL, method="POST", data=body)


def refresh_access_token(client_id: str, client_secret: str, refresh_token: str) -> dict:
    body = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        }
    ).encode("utf-8")
    return request_json(TOKEN_URL, method="POST", data=body)


def save_tokens(tokens: dict, tokens_file: Path = TOKENS_PATH) -> None:
    tokens_file.parent.mkdir(parents=True, exist_ok=True)
    tokens_file.write_text(json.dumps(tokens, indent=2), encoding="utf-8")


def load_tokens(tokens_file: Path = TOKENS_PATH) -> Optional[dict]:
    if tokens_file.exists():
        return json.loads(tokens_file.read_text(encoding="utf-8"))
    return None


def ensure_access_token(client_id: str, client_secret: str, tokens_file: Path = TOKENS_PATH) -> str:
    tokens = load_tokens(tokens_file)
    now = int(time.time())

    if tokens and tokens.get("refresh_token"):
        expires_at = int(tokens.get("expires_at", 0))
        if expires_at > now + 60 and tokens.get("access_token"):
            return tokens["access_token"]

        refreshed = refresh_access_token(client_id, client_secret, tokens["refresh_token"])
        save_tokens(refreshed, tokens_file)
        return refreshed["access_token"]

    tokens = run_local_oauth_flow(client_id, client_secret)
    save_tokens(tokens, tokens_file)
    return tokens["access_token"]


def run_local_oauth_flow(client_id: str, client_secret: str) -> dict:
    state = secrets.token_urlsafe(16)
    auth_code_holder: Dict[str, str] = {}

    class OAuthHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            params = urllib.parse.parse_qs(parsed.query)

            if parsed.path != "/exchange_token":
                self.send_error(404, "Not found")
                return

            if params.get("error") == ["access_denied"]:
                self.respond("Strava authorization was denied. You can close this window.")
                auth_code_holder["error"] = "access_denied"
                return

            if params.get("state", [""])[0] != state:
                self.respond("State mismatch. You can close this window.")
                auth_code_holder["error"] = "state_mismatch"
                return

            code = params.get("code", [""])[0]
            scope = params.get("scope", [""])[0]
            if not code:
                self.respond("Missing authorization code. You can close this window.")
                auth_code_holder["error"] = "missing_code"
                return
            if "activity:write" not in scope.split(","):
                self.respond("Missing activity:write scope. You can close this window.")
                auth_code_holder["error"] = "missing_scope"
                return

            auth_code_holder["code"] = code
            self.respond("Strava authorization succeeded. You can close this window.")

        def log_message(self, format: str, *args) -> None:  # noqa: A003
            return

        def respond(self, text: str) -> None:
            body = text.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = HTTPServer(("127.0.0.1", 8765), OAuthHandler)
    auth_params = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri(),
            "response_type": "code",
            "approval_prompt": "auto",
            "scope": "activity:write",
            "state": state,
        }
    )
    url = f"{AUTH_URL}?{auth_params}"

    print("Opening Strava authorization page in your browser...")
    print(url)
    webbrowser.open(url)

    while "code" not in auth_code_holder and "error" not in auth_code_holder:
        server.handle_request()

    server.server_close()

    if "error" in auth_code_holder:
        raise SystemExit(f"OAuth failed: {auth_code_holder['error']}")

    return exchange_code_for_tokens(client_id, client_secret, auth_code_holder["code"])


def file_data_type(path: Path) -> str:
    suffixes = "".join(path.suffixes).lower()
    if suffixes.endswith(".fit.gz"):
        return "fit.gz"
    if suffixes.endswith(".tcx.gz"):
        return "tcx.gz"
    if suffixes.endswith(".gpx.gz"):
        return "gpx.gz"
    if suffixes.endswith(".fit"):
        return "fit"
    if suffixes.endswith(".tcx"):
        return "tcx"
    if suffixes.endswith(".gpx"):
        return "gpx"
    raise SystemExit("Unsupported file extension. Use .fit, .tcx, .gpx, or their .gz variants.")


def multipart_body(fields: Dict[str, str], file_field: str, file_path: Path) -> Tuple[bytes, str]:
    boundary = f"----HealthSync{secrets.token_hex(16)}"
    parts: List[bytes] = []

    for name, value in fields.items():
        parts.append(f"--{boundary}\r\n".encode("utf-8"))
        parts.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"))
        parts.append(value.encode("utf-8"))
        parts.append(b"\r\n")

    parts.append(f"--{boundary}\r\n".encode("utf-8"))
    parts.append(
        (
            f'Content-Disposition: form-data; name="{file_field}"; '
            f'filename="{file_path.name}"\r\n'
        ).encode("utf-8")
    )
    parts.append(b"Content-Type: application/octet-stream\r\n\r\n")
    parts.append(file_path.read_bytes())
    parts.append(b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))

    return b"".join(parts), boundary


def upload_file(
    *,
    access_token: str,
    file_path: Path,
    name: Optional[str],
    description: Optional[str],
    sport_type: Optional[str],
    commute: bool,
    trainer: bool,
) -> dict:
    fields = {
        "data_type": file_data_type(file_path),
        "external_id": file_path.name,
    }
    if name:
        fields["name"] = name
    if description:
        fields["description"] = description
    if sport_type:
        fields["sport_type"] = sport_type
    if commute:
        fields["commute"] = "1"
    if trainer:
        fields["trainer"] = "1"

    body, boundary = multipart_body(fields, "file", file_path)
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": f"multipart/form-data; boundary={boundary}",
    }
    return request_json(UPLOAD_URL, method="POST", data=body, headers=headers)


def get_upload_status(access_token: str, upload_id: str) -> dict:
    headers = {"Authorization": f"Bearer {access_token}"}
    return request_json(f"{UPLOAD_URL}/{upload_id}", headers=headers)


def main() -> None:
    args = parse_args()
    file_path = Path(args.file).expanduser().resolve()
    if not file_path.exists():
        raise SystemExit(f"File not found: {file_path}")

    config = load_config()
    client_id = require_setting("STRAVA_CLIENT_ID", config)
    client_secret = require_setting("STRAVA_CLIENT_SECRET", config)
    access_token = ensure_access_token(client_id, client_secret)

    upload = upload_file(
        access_token=access_token,
        file_path=file_path,
        name=args.name,
        description=args.description,
        sport_type=args.sport_type,
        commute=args.commute,
        trainer=args.trainer,
    )
    upload_id = str(upload["id"])
    print(f"Upload accepted. upload_id={upload_id}")

    while True:
        status = get_upload_status(access_token, upload_id)
        error = status.get("error")
        activity_id = status.get("activity_id")
        print(status.get("status", "Unknown status"))

        if error:
            raise SystemExit(f"Strava rejected the upload: {error}")
        if activity_id:
            print(f"Activity created successfully. activity_id={activity_id}")
            return

        time.sleep(args.poll_interval)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
