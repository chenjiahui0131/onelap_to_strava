#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import random
import shutil
import string
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

from upload_to_strava import ensure_access_token, get_upload_status, upload_file


ONELAP_LOGIN_URL = "https://www.onelap.cn/api/login"
ONELAP_ANALYSIS_LIST_URL = "https://u.onelap.cn/analysis/list"
ONELAP_SIGN_KEY = "fe9f8382418fcdeb136461cac6acae7b"
SYNC_ACCOUNTS_PATH = Path(".sync_accounts.json")
STATE_PATH = Path(".onelap_sync_state.json")
LOG_PATH = Path(".onelap_sync.log")
TOKENS_DIR = Path(".strava_tokens")


def main() -> None:
    config = load_sync_config()
    state = load_state()

    download_root = Path(config.get("download_root", "./.onelap_downloads")).expanduser().resolve()
    archive_root = Path(config.get("archive_root", "./uploaded")).expanduser().resolve()

    synced_total = 0
    for account in config["accounts"]:
        synced_total += sync_account(
            account=account,
            state=state,
            download_root=download_root,
            archive_root=archive_root,
        )
        save_state(state)

    if synced_total == 0:
        log("No new Onelap activities to sync for any account")


def sync_account(*, account: dict, state: dict, download_root: Path, archive_root: Path) -> int:
    account_key = account_state_key(account)
    username = str(account["onelap"]["username"])
    state_entry = ensure_account_state(state, account)
    last_synced_at = parse_sync_timestamp(state_entry["last_synced_at"])

    access_token = ensure_access_token(
        str(account["strava"]["client_id"]),
        str(account["strava"]["client_secret"]),
        tokens_file=strava_tokens_path(account_key),
    )
    onelap_token = onelap_login(
        username=username,
        password=str(account["onelap"]["password"]),
    )

    records = sorted(fetch_activity_records(onelap_token), key=record_sort_key)
    pending_dir = download_root / account_key / "pending"
    failed_dir = download_root / account_key / "failed"
    uploaded_dir = archive_root / sanitize_path_component(username)

    synced = 0
    for record in records:
        record_id = str(record["_id"])
        activity_at = parse_activity_datetime(record)
        if activity_at <= last_synced_at:
            continue

        pending_dir.mkdir(parents=True, exist_ok=True)
        file_name = record.get("fileKey") or f"{record_id}.fit"
        pending_path = pending_dir / sanitize_filename(file_name)

        try:
            log(f"[{account_key}] Downloading Onelap FIT for record {record_id} ({record.get('date', 'unknown date')})")
            download_file(record["durl"], pending_path)

            upload = upload_file(
                access_token=access_token,
                file_path=pending_path,
                name=record.get("name") or None,
                description="",
                sport_type="Ride",
                commute=False,
                trainer=False,
            )
            upload_id = str(upload["id"])
            log(f"[{account_key}] Strava accepted {pending_path.name}: upload_id={upload_id}")

            activity_id = wait_for_activity(access_token, upload_id)
            archived_path = archive_file(pending_path, uploaded_dir)
            log(f"[{account_key}] Strava activity created for {record_id}: activity_id={activity_id}")
            log(f"[{account_key}] Archived downloaded FIT to {archived_path}")

            last_synced_at = max(last_synced_at, activity_at)
            state_entry["last_synced_at"] = format_sync_timestamp(last_synced_at)
            state_entry["last_record"] = {
                "id": record_id,
                "date": record.get("date"),
                "file_name": archived_path.name,
                "activity_id": activity_id,
                "synced_at": timestamp(),
            }
            synced += 1
        except Exception as exc:
            failed_path = archive_file_if_present(pending_path, failed_dir, fallback_name=file_name)
            write_failure_note(
                failed_path=failed_path,
                original_path=pending_path,
                error_message=str(exc),
                record=record,
                account_key=account_key,
            )
            log(f"[{account_key}] Failed to sync record {record_id}: {exc}")
            log(f"[{account_key}] Moved failed download to {failed_path}")

    if synced == 0:
        log(f"[{account_key}] No new Onelap activities after {format_sync_timestamp(last_synced_at)}")
    return synced


def load_sync_config() -> dict:
    if not SYNC_ACCOUNTS_PATH.exists():
        raise SystemExit(f"Missing {SYNC_ACCOUNTS_PATH}. Copy .sync_accounts.example.json first.")
    config = json.loads(SYNC_ACCOUNTS_PATH.read_text(encoding="utf-8"))
    if not config.get("accounts"):
        raise SystemExit(f"No accounts configured in {SYNC_ACCOUNTS_PATH}")
    return config


def load_state() -> dict:
    if not STATE_PATH.exists():
        state = {"accounts": {}}
        save_state(state)
        return state
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def save_state(state: dict) -> None:
    STATE_PATH.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")


def ensure_account_state(state: dict, account: dict) -> dict:
    accounts_state = state.setdefault("accounts", {})
    account_key = account_state_key(account)
    if account_key not in accounts_state:
        accounts_state[account_key] = {
            "username": str(account["onelap"]["username"]),
            "last_synced_at": initial_sync_timestamp(account),
        }
    return accounts_state[account_key]


def initial_sync_timestamp(account: dict) -> str:
    if account.get("sync_start_at"):
        return str(account["sync_start_at"])
    if account.get("sync_start_datetime"):
        return str(account["sync_start_datetime"])
    if account.get("sync_start_date"):
        return f"{account['sync_start_date']} 00:00:00"
    return format_sync_timestamp(datetime.now())


def account_state_key(account: dict) -> str:
    if account.get("name"):
        return sanitize_path_component(str(account["name"]))
    return sanitize_path_component(str(account["onelap"]["username"]))


def strava_tokens_path(account_key: str) -> Path:
    return TOKENS_DIR / f"{account_key}.json"


def onelap_login(*, username: str, password: str) -> str:
    password_md5 = hashlib.md5(password.encode("utf-8")).hexdigest()
    params = {"account": username, "password": password_md5}
    signed_headers = generate_signed_headers(params)

    req = urllib.request.Request(
        ONELAP_LOGIN_URL,
        data=json.dumps(params).encode("utf-8"),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Referer": "https://www.onelap.cn/login.html",
            **signed_headers,
        },
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))

    if payload.get("code") != 200:
        raise RuntimeError(f"Onelap login failed: {payload}")
    return payload["data"][0]["token"]


def generate_signed_headers(params: dict) -> Dict[str, str]:
    nonce = "".join(random.choice(string.ascii_letters + string.digits) for _ in range(16))
    timestamp = str(int(time.time()))
    all_params = {**params, "nonce": nonce, "timestamp": timestamp}
    string_to_sign = "&".join(f"{key}={all_params[key]}" for key in sorted(all_params))
    string_to_sign += f"&key={ONELAP_SIGN_KEY}"
    sign = hashlib.md5(string_to_sign.encode("utf-8")).hexdigest()
    return {"nonce": nonce, "timestamp": timestamp, "sign": sign}


def fetch_activity_records(token: str) -> List[dict]:
    query = urllib.parse.urlencode({"tk": token})
    url = f"{ONELAP_ANALYSIS_LIST_URL}?{query}"
    req = urllib.request.Request(
        url,
        headers={"Referer": f"https://u.onelap.cn/analysis?tk={urllib.parse.quote(token, safe='')}"},
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        payload = json.loads(response.read().decode("utf-8"))

    if payload.get("code") != 200:
        raise RuntimeError(f"Onelap activity list failed: {payload}")
    return payload.get("data", [])


def record_sort_key(record: dict) -> Tuple[int, int]:
    return (int(record.get("startRidingTime", 0)), int(record.get("created_at", 0)))


def parse_activity_datetime(record: dict) -> datetime:
    if record.get("date"):
        return datetime.strptime(record["date"], "%Y-%m-%d %H:%M")
    if record.get("startRidingTime"):
        return datetime.fromtimestamp(record["startRidingTime"] / 1000)
    raise RuntimeError(f"Missing activity date in record {record.get('_id')}")


def parse_sync_timestamp(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")


def format_sync_timestamp(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S")


def download_file(url: str, destination: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "health-sync/1.0"})
    with urllib.request.urlopen(req, timeout=60) as response:
        destination.write_bytes(response.read())


def wait_for_activity(access_token: str, upload_id: str, poll_interval: float = 1.5) -> str:
    while True:
        status = get_upload_status(access_token, upload_id)
        error = status.get("error")
        activity_id = status.get("activity_id")

        if error:
            raise RuntimeError(f"Strava rejected the upload: {error}")
        if activity_id:
            return str(activity_id)

        time.sleep(poll_interval)


def archive_file(file_path: Path, archive_directory: Path) -> Path:
    archive_directory.mkdir(parents=True, exist_ok=True)
    destination = unique_destination(file_path.name, archive_directory)
    shutil.move(str(file_path), str(destination))
    return destination


def archive_file_if_present(file_path: Path, archive_directory: Path, fallback_name: str) -> Path:
    archive_directory.mkdir(parents=True, exist_ok=True)
    if file_path.exists():
        return archive_file(file_path, archive_directory)
    destination = unique_destination(fallback_name, archive_directory)
    destination.touch(exist_ok=True)
    return destination


def unique_destination(filename: str, archive_directory: Path) -> Path:
    candidate = archive_directory / filename
    if not candidate.exists():
        return candidate

    source = Path(filename)
    counter = 1
    while True:
        renamed = archive_directory / f"{source.stem}-{counter}{source.suffix}"
        if not renamed.exists():
            return renamed
        counter += 1


def write_failure_note(*, failed_path: Path, original_path: Path, error_message: str, record: dict, account_key: str) -> None:
    note_path = failed_path.with_suffix(f"{failed_path.suffix}.txt")
    contents = "\n".join(
        [
            f"Failed at: {timestamp()}",
            f"Account: {account_key}",
            f"Record ID: {record.get('_id', '')}",
            f"Record date: {record.get('date', '')}",
            f"Original path: {original_path}",
            f"Archived path: {failed_path}",
            f"Reason: {error_message}",
            "",
        ]
    )
    note_path.write_text(contents, encoding="utf-8")


def sanitize_filename(filename: str) -> str:
    return filename.replace("/", "_")


def sanitize_path_component(value: str) -> str:
    return "".join(char if char.isalnum() or char in "._-@" else "_" for char in value)


def timestamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def log(message: str) -> None:
    line = f"[{timestamp()}] {message}"
    print(line)
    with LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
