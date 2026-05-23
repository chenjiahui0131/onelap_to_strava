#!/usr/bin/env python3
from __future__ import annotations

import base64
import hashlib
import json
import os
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
ONELAP_RECORD_LIST_URL = "https://u.onelap.cn/api/otm/ride_record/list"
ONELAP_RECORD_DETAIL_URL = "https://u.onelap.cn/api/otm/ride_record/analysis"
ONELAP_FIT_CONTENT_URL = "https://u.onelap.cn/api/otm/ride_record/analysis/fit_content"
ONELAP_SIGN_KEY = "fe9f8382418fcdeb136461cac6acae7b"
SYNC_ACCOUNTS_PATH = Path(".sync_accounts.json")
TOKENS_DIR = Path(".strava_tokens")
STATE_VERSION = 3
DEFAULT_LOOKBACK_DAYS = 3
DEFAULT_FALLBACK_RECORDS = 5
DEFAULT_RECENT_SYNCED_IDS_LIMIT = 25
STATE_PATH_ENV = "ONELAP_SYNC_STATE_PATH"
LOG_PATH_ENV = "ONELAP_SYNC_LOG_PATH"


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
    baseline_synced_at = parse_sync_timestamp(state_entry["baseline_synced_at"])
    last_synced_at = parse_sync_timestamp(state_entry["last_synced_at"])
    recent_synced_ids = list(state_entry.get("recent_synced_record_ids", []))
    permanently_rejected_records = dict(state_entry.get("permanently_rejected_records", {}))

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
    candidate_records = select_candidate_records(records)
    pending_dir = download_root / account_key / "pending"
    failed_dir = download_root / account_key / "failed"
    uploaded_dir = archive_root / sanitize_path_component(username)

    synced = 0
    permanently_skipped = 0
    for record in candidate_records:
        record_id = str(record["_id"])
        activity_at = parse_activity_datetime(record)
        if record_id in recent_synced_ids:
            continue
        if record_id in permanently_rejected_records:
            permanently_skipped += 1
            continue
        if activity_at <= baseline_synced_at:
            continue

        pending_dir.mkdir(parents=True, exist_ok=True)
        file_name = build_record_filename(record, record_id)
        pending_path = pending_dir / file_name

        try:
            if not record.get("durl"):
                detail_record = fetch_activity_record_detail(onelap_token, record_id)
                record.update(detail_record)
                file_name = build_record_filename(record, record_id)
                pending_path = pending_dir / file_name

            log(f"[{account_key}] Downloading Onelap FIT for record {record_id} ({record.get('date', 'unknown date')})")
            download_file(build_fit_download_url(record), pending_path, token=onelap_token)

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
            recent_synced_ids = append_recent_record_id(recent_synced_ids, record_id)
            state_entry["recent_synced_record_ids"] = recent_synced_ids
            state_entry["last_record"] = {
                "id": record_id,
                "date": record.get("date"),
                "file_name": archived_path.name,
                "activity_id": activity_id,
                "synced_at": timestamp(),
            }
            synced += 1
        except Exception as exc:
            error_message = str(exc)
            failed_path = archive_file_if_present(pending_path, failed_dir, fallback_name=file_name)
            write_failure_note(
                failed_path=failed_path,
                original_path=pending_path,
                error_message=error_message,
                record=record,
                account_key=account_key,
            )
            if is_strava_rejection_error(error_message):
                permanently_rejected_records[record_id] = {
                    "reason": error_message,
                    "record_date": record.get("date"),
                    "file_name": failed_path.name,
                    "rejected_at": timestamp(),
                }
                state_entry["permanently_rejected_records"] = permanently_rejected_records
                log(f"[{account_key}] Marked record {record_id} as permanently rejected by Strava")
            log(f"[{account_key}] Failed to sync record {record_id}: {exc}")
            log(f"[{account_key}] Moved failed download to {failed_path}")

    if synced == 0:
        message = (
            f"[{account_key}] No eligible Onelap activities found in the recent lookback window "
            f"(last_synced_at={format_sync_timestamp(last_synced_at)})"
        )
        if permanently_skipped:
            message += f"; skipped {permanently_skipped} permanently rejected record(s)"
        log(message)
    return synced


def load_sync_config() -> dict:
    if not SYNC_ACCOUNTS_PATH.exists():
        raise SystemExit(f"Missing {SYNC_ACCOUNTS_PATH}. Copy .sync_accounts.example.json first.")
    config = json.loads(SYNC_ACCOUNTS_PATH.read_text(encoding="utf-8"))
    if not config.get("accounts"):
        raise SystemExit(f"No accounts configured in {SYNC_ACCOUNTS_PATH}")
    return config


def load_state() -> dict:
    state_path = get_state_path()
    if not state_path.exists():
        state = default_state()
        save_state(state)
        return state
    state = json.loads(state_path.read_text(encoding="utf-8"))
    return migrate_state(state, state_path)


def save_state(state: dict) -> None:
    state["version"] = STATE_VERSION
    get_state_path().write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")


def ensure_account_state(state: dict, account: dict) -> dict:
    accounts_state = state.setdefault("accounts", {})
    account_key = account_state_key(account)
    if account_key not in accounts_state:
        accounts_state[account_key] = {
            "username": str(account["onelap"]["username"]),
            "baseline_synced_at": initial_sync_timestamp(account),
            "last_synced_at": initial_sync_timestamp(account),
            "recent_synced_record_ids": [],
            "permanently_rejected_records": {},
        }
    state_entry = accounts_state[account_key]
    state_entry.setdefault("username", str(account["onelap"]["username"]))
    initial_timestamp = initial_sync_timestamp(account)
    state_entry.setdefault("baseline_synced_at", state_entry.get("last_synced_at", initial_timestamp))
    state_entry.setdefault("last_synced_at", initial_timestamp)
    state_entry["recent_synced_record_ids"] = normalize_recent_synced_ids(
        state_entry.get("recent_synced_record_ids", [])
    )
    state_entry["permanently_rejected_records"] = normalize_permanent_rejections(
        state_entry.get("permanently_rejected_records", {})
    )
    return state_entry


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


def select_candidate_records(records: List[dict]) -> List[dict]:
    if not records:
        return []

    latest_records = sorted(records, key=record_sort_key)
    cutoff = datetime.now().timestamp() - (DEFAULT_LOOKBACK_DAYS * 24 * 60 * 60)
    recent_records = [
        record for record in latest_records
        if activity_timestamp(record) >= cutoff
    ]
    if recent_records:
        return recent_records
    return latest_records[-DEFAULT_FALLBACK_RECORDS:]


def activity_timestamp(record: dict) -> float:
    return parse_activity_datetime(record).timestamp()


def append_recent_record_id(record_ids: List[str], record_id: str) -> List[str]:
    updated = [value for value in record_ids if value != record_id]
    updated.append(record_id)
    return updated[-DEFAULT_RECENT_SYNCED_IDS_LIMIT:]


def normalize_recent_synced_ids(values: List[str]) -> List[str]:
    normalized: List[str] = []
    for value in values:
        if not value:
            continue
        record_id = str(value)
        if record_id in normalized:
            continue
        normalized.append(record_id)
    return normalized[-DEFAULT_RECENT_SYNCED_IDS_LIMIT:]


def default_state() -> dict:
    return {"version": STATE_VERSION, "accounts": {}}


def get_state_path() -> Path:
    raw_path = os.environ.get(STATE_PATH_ENV, ".onelap_sync_state.json")
    return Path(raw_path).expanduser().resolve()


def get_log_path() -> Path:
    raw_path = os.environ.get(LOG_PATH_ENV, ".onelap_sync.log")
    return Path(raw_path).expanduser().resolve()


def migrate_state(state: dict, state_path: Path) -> dict:
    version = int(state.get("version", 1))
    if version == STATE_VERSION:
        return state

    migrated = state
    if version < 2:
        migrated = migrate_state_v1_to_v2(migrated)
        version = 2
    if version < 3:
        migrated = migrate_state_v2_to_v3(migrated)
        version = 3

    backup_state_file(state_path, int(state.get("version", 1)))
    save_state(migrated)

    return migrated


def migrate_state_v1_to_v2(state: dict) -> dict:
    migrated = {
        "version": STATE_VERSION,
        "accounts": {},
    }
    for account_key, entry in state.get("accounts", {}).items():
        last_record = entry.get("last_record", {})
        recent_synced_record_ids: List[str] = []
        if last_record.get("id"):
            recent_synced_record_ids.append(str(last_record["id"]))

        migrated["accounts"][account_key] = {
            "username": entry.get("username", account_key),
            "baseline_synced_at": entry.get("last_synced_at", format_sync_timestamp(datetime.now())),
            "last_synced_at": entry.get("last_synced_at", format_sync_timestamp(datetime.now())),
            "last_record": last_record,
            "recent_synced_record_ids": recent_synced_record_ids,
        }
    return migrated


def migrate_state_v2_to_v3(state: dict) -> dict:
    migrated = {
        "version": STATE_VERSION,
        "accounts": {},
    }
    for account_key, entry in state.get("accounts", {}).items():
        migrated["accounts"][account_key] = {
            **entry,
            "permanently_rejected_records": normalize_permanent_rejections(
                entry.get("permanently_rejected_records", {})
            ),
        }
    return migrated


def backup_state_file(state_path: Path, version: int) -> None:
    backup_path = state_path.with_name(f"{state_path.name}.v{version}.bak")
    if backup_path.exists():
        return
    shutil.copy2(str(state_path), str(backup_path))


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
    records: List[dict] = []
    page = 1
    limit = 100

    while True:
        payload = request_onelap_json(
            token,
            ONELAP_RECORD_LIST_URL,
            method="POST",
            data={"page": page, "limit": limit},
            referer="https://u.onelap.cn/record",
        )
        data = payload.get("data", {})
        page_records = data.get("list", [])
        records.extend(normalize_record_summary(record) for record in page_records)

        pagination = data.get("pagination", {})
        has_more = bool(pagination.get("has_more"))
        if not has_more or not page_records:
            break
        page += 1

    return records


def fetch_activity_record_detail(token: str, record_id: str) -> dict:
    payload = request_onelap_json(
        token,
        f"{ONELAP_RECORD_DETAIL_URL}/{record_id}",
        referer="https://u.onelap.cn/record/details",
    )
    riding_record = payload.get("data", {}).get("ridingRecord", {})
    if not riding_record:
        raise RuntimeError(f"Onelap record detail missing ridingRecord: {payload}")
    return normalize_record_detail(riding_record)


def request_onelap_json(
    token: str,
    url: str,
    *,
    method: str = "GET",
    data: dict | None = None,
    referer: str = "https://u.onelap.cn/record",
) -> dict:
    body = None
    headers = {
        "Authorization": token,
        "Referer": referer,
    }
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as response:
        content_type = response.headers.get("Content-Type", "")
        text = response.read().decode("utf-8", errors="replace")

    if "json" not in content_type.lower():
        raise RuntimeError(f"Onelap API returned non-JSON content for {url}: {content_type}")

    payload = json.loads(text)
    if payload.get("code") != 200:
        raise RuntimeError(f"Onelap API request failed for {url}: {payload}")
    return payload


def normalize_record_summary(record: dict) -> dict:
    record_id = str(record.get("id") or record.get("_id") or "")
    if not record_id:
        raise RuntimeError(f"Onelap record summary missing id: {record}")

    normalized = {
        "_id": record_id,
        "date": record.get("start_riding_time") or record.get("date"),
        "created_at": normalize_record_time_value(record.get("created_at")),
        "startRidingTime": normalize_record_time_value(record.get("start_riding_time")),
        "name": record.get("name"),
    }
    return normalized


def normalize_record_detail(record: dict) -> dict:
    return {
        "_id": str(record.get("_id") or record.get("id") or ""),
        "date": record.get("startRidingTime") and datetime.fromtimestamp(record["startRidingTime"] / 1000).strftime("%Y-%m-%d %H:%M")
        or record.get("date"),
        "created_at": normalize_record_time_value(record.get("created_at")),
        "startRidingTime": normalize_record_time_value(record.get("startRidingTime")),
        "name": record.get("name"),
        "fileKey": record.get("fileKey") or record.get("fitUrl"),
        "fitUrl": record.get("fitUrl"),
        "durl": record.get("durl"),
    }


def normalize_record_time_value(value: object) -> object:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(value, fmt)
                timestamp = dt.timestamp()
                if fmt == "%Y-%m-%d":
                    return int(timestamp)
                return int(timestamp * 1000)
            except ValueError:
                continue
        try:
            return int(value)
        except ValueError:
            return value
    return value


def record_sort_key(record: dict) -> Tuple[int, int]:
    return (safe_int(record.get("startRidingTime")), safe_int(record.get("created_at")))


def safe_int(value: object) -> int:
    if value in (None, ""):
        return 0
    return int(value)


def parse_activity_datetime(record: dict) -> datetime:
    if record.get("date"):
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(record["date"], fmt)
            except ValueError:
                continue
    if record.get("startRidingTime"):
        return datetime.fromtimestamp(record["startRidingTime"] / 1000)
    if record.get("created_at"):
        return datetime.fromtimestamp(safe_int(record["created_at"]))
    raise RuntimeError(f"Missing activity date in record {record.get('_id')}")


def normalize_permanent_rejections(records: dict) -> dict:
    normalized = {}
    for record_id, info in records.items():
        if not record_id:
            continue
        normalized[str(record_id)] = dict(info or {})
    return normalized


def is_strava_rejection_error(error_message: str) -> bool:
    return error_message.startswith("Strava rejected the upload:")


def parse_sync_timestamp(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")


def format_sync_timestamp(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S")


def build_fit_download_url(record: dict) -> str:
    fit_path = record.get("fitUrl")
    if fit_path:
        encoded_path = base64.b64encode(str(fit_path).encode("utf-8")).decode("ascii")
        return f"{ONELAP_FIT_CONTENT_URL}/{encoded_path}"
    if record.get("durl"):
        return str(record["durl"])
    raise RuntimeError(f"Missing downloadable FIT url in record {record.get('_id')}")


def download_file(url: str, destination: Path, token: str | None = None) -> None:
    headers = {"User-Agent": "health-sync/1.0"}
    if token:
        headers["Authorization"] = token
        headers["Referer"] = "https://u.onelap.cn/record/details"
    req = urllib.request.Request(url, headers=headers)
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
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.touch(exist_ok=True)
    return destination


def unique_destination(filename: str, archive_directory: Path) -> Path:
    safe_filename = build_archive_filename(filename)
    candidate = archive_directory / safe_filename
    if not candidate.exists():
        return candidate

    source = Path(safe_filename)
    counter = 1
    while True:
        renamed = archive_directory / f"{source.stem}-{counter}{source.suffix}"
        if not renamed.exists():
            return renamed
        counter += 1


def build_record_filename(record: dict, record_id: str) -> str:
    raw_name = str(record.get("fileKey") or record.get("fitUrl") or f"{record_id}.fit")
    return build_archive_filename(raw_name)


def build_archive_filename(filename: str) -> str:
    name = Path(str(filename)).name or "download.fit"
    return sanitize_filename(name)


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
    log_path = get_log_path()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
