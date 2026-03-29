#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Dict, Optional

from sync_onelap_to_strava import (
    SYNC_ACCOUNTS_PATH,
    account_state_key,
    fetch_activity_records,
    onelap_login,
)


KEY_ALIASES = {
    "onelap账号": "onelap_username",
    "onelap密码": "onelap_password",
    "strava client id": "strava_client_id",
    "strava client secret": "strava_client_secret",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate and add a new Onelap/Strava account.")
    parser.add_argument("info_file", help="Path to a text file containing OneLap and Strava credentials.")
    parser.add_argument("--name", help="Optional account name override. Defaults to the OneLap username.")
    parser.add_argument(
        "--sync-start-at",
        help="Optional initial sync timestamp in 'YYYY-MM-DD HH:MM:SS'. "
        "If omitted for a new account, the runtime will default to the current time.",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    info = parse_info_file(Path(args.info_file).expanduser().resolve())

    username = require_field(info, "onelap_username")
    password = require_field(info, "onelap_password")
    client_id = require_field(info, "strava_client_id")
    client_secret = require_field(info, "strava_client_secret")
    account_name = args.name or username

    validate_onelap_account(username=username, password=password)
    upsert_account(
        account_name=account_name,
        username=username,
        password=password,
        client_id=client_id,
        client_secret=client_secret,
        sync_start_at=args.sync_start_at,
    )

    print(f"Validated OneLap account: {username}")
    print(f"Added/updated account in {SYNC_ACCOUNTS_PATH}: {account_name}")
    print("Next step: authorize Strava locally for this account with:")
    print(f"  python3 authorize_strava_account.py {account_name}")


def parse_info_file(path: Path) -> Dict[str, str]:
    if not path.exists():
        raise SystemExit(f"Info file not found: {path}")

    result: Dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        delimiter = "：" if "：" in line else ":"
        if delimiter not in line:
            continue
        key, value = [part.strip() for part in line.split(delimiter, 1)]
        canonical_key = KEY_ALIASES.get(key.strip().lower())
        if canonical_key:
            result[canonical_key] = value

    return result


def require_field(values: Dict[str, str], key: str) -> str:
    value = values.get(key)
    if not value:
        raise SystemExit(f"Missing required field: {key}")
    return value


def validate_onelap_account(*, username: str, password: str) -> None:
    token = onelap_login(username=username, password=password)
    records = fetch_activity_records(token)
    print(f"OneLap validation succeeded: fetched {len(records)} activities for {username}")


def upsert_account(
    *,
    account_name: str,
    username: str,
    password: str,
    client_id: str,
    client_secret: str,
    sync_start_at: Optional[str],
) -> None:
    config = json.loads(SYNC_ACCOUNTS_PATH.read_text(encoding="utf-8"))
    accounts = config.setdefault("accounts", [])

    new_account = {
        "name": account_name,
        "onelap": {
            "username": username,
            "password": password,
        },
        "strava": {
            "client_id": client_id,
            "client_secret": client_secret,
        },
    }
    if sync_start_at:
        new_account["sync_start_at"] = sync_start_at

    for index, account in enumerate(accounts):
        if account.get("name") == account_name or account.get("onelap", {}).get("username") == username:
            merged_account = dict(account)
            merged_account.update(new_account)
            if not sync_start_at and "sync_start_at" in account:
                merged_account["sync_start_at"] = account["sync_start_at"]
            accounts[index] = merged_account
            break
    else:
        accounts.append(new_account)

    config["accounts"] = sorted(accounts, key=account_state_key)
    SYNC_ACCOUNTS_PATH.write_text(json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
