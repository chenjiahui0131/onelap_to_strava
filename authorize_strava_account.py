#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json

from sync_onelap_to_strava import SYNC_ACCOUNTS_PATH, account_state_key, strava_tokens_path
from upload_to_strava import ensure_access_token


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Authorize Strava for one configured sync account.")
    parser.add_argument("account", help="Account name or OneLap username from .sync_accounts.json")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = json.loads(SYNC_ACCOUNTS_PATH.read_text(encoding="utf-8"))
    account = find_account(config, args.account)
    account_key = account_state_key(account)

    access_token = ensure_access_token(
        str(account["strava"]["client_id"]),
        str(account["strava"]["client_secret"]),
        tokens_file=strava_tokens_path(account_key),
    )
    print(f"Strava authorization succeeded for {account_key}")
    print(f"Token file: {strava_tokens_path(account_key)}")
    print(f"Access token starts with: {access_token[:12]}...")


def find_account(config: dict, requested_account: str) -> dict:
    for account in config.get("accounts", []):
        if account.get("name") == requested_account:
            return account
        if account.get("onelap", {}).get("username") == requested_account:
            return account
    raise SystemExit(f"Account not found in {SYNC_ACCOUNTS_PATH}: {requested_account}")


if __name__ == "__main__":
    main()
