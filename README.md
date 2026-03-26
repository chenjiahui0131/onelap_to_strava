# Health Sync for Strava

Scheduled macOS automation for syncing Onelap web activities to Strava across multiple account pairs.

## Features

- Sync new Onelap web activities to Strava on a schedule
- Support multiple Onelap and Strava account pairs with isolated state
- Keep a separate `last_synced_at` watermark for each account
- Store separate Strava OAuth tokens for each account in `.strava_tokens/`
- Archive successful FIT files per account under `uploaded/[username]/`
- Write a sibling `.txt` file for each failed upload with the error reason

## Project Files

- [`sync_onelap_to_strava.py`](./sync_onelap_to_strava.py): Logs into Onelap Web, downloads new FIT files, and uploads them to Strava
- [`upload_to_strava.py`](./upload_to_strava.py): Strava uploader with OAuth token refresh
- [`install_onelap_sync.sh`](./install_onelap_sync.sh): Installs the scheduled Onelap sync `launchd` agent
- [`uninstall_onelap_sync.sh`](./uninstall_onelap_sync.sh): Removes the scheduled Onelap sync `launchd` agent
- [`com.coffee.healthsync.onelap-sync.plist.template`](./com.coffee.healthsync.onelap-sync.plist.template): Template for the scheduled sync agent
- [`.sync_accounts.example.json`](./.sync_accounts.example.json): Example multi-account config for Onelap and Strava pairs

## Requirements

1. macOS with `launchd`
2. Python 3.10+
3. A Strava API application created at `https://www.strava.com/settings/api`
4. Strava callback domain configured to allow `localhost` or `127.0.0.1`

## Configuration

Copy the example config and fill in your own credentials:

```bash
cp .sync_accounts.example.json .sync_accounts.json
```

Example multi-account sync config:

```json
{
  "poll_interval_minutes": 15,
  "download_root": "./.onelap_downloads",
  "archive_root": "./uploaded",
  "accounts": [
    {
      "name": "coffee",
      "onelap": {
        "username": "YOUR_ONELAP_PHONE_OR_EMAIL",
        "password": "YOUR_ONELAP_PASSWORD"
      },
      "strava": {
        "client_id": "YOUR_STRAVA_CLIENT_ID",
        "client_secret": "YOUR_STRAVA_CLIENT_SECRET"
      },
      "sync_start_at": "2026-03-26 00:00:00"
    }
  ]
}
```

Behavior notes:

- Each configured account gets its own state entry in `.onelap_sync_state.json`
- Each configured account gets its own token file in `.strava_tokens/`
- If a newly added account omits `sync_start_at`, the initial watermark defaults to the current time
- Uploaded Strava activities use an empty description by default
- Successful uploads are archived to `uploaded/[username]/`
- Failed downloads stay under `.onelap_downloads/<account>/failed/`

## Manual Sync

Run a one-off sync from Onelap Web to Strava:

```bash
python3 sync_onelap_to_strava.py
```

## Scheduled Onelap Sync

Install the scheduled macOS sync service:

```bash
./install_onelap_sync.sh
```

Remove it later if you do not need it:

```bash
./uninstall_onelap_sync.sh
```

## Useful Commands

```bash
launchctl print gui/$(id -u)/com.coffee.healthsync.onelap-sync
launchctl kickstart -k gui/$(id -u)/com.coffee.healthsync.onelap-sync
tail -f .onelap_sync.stdout.log
tail -f .onelap_sync.stderr.log
tail -f .onelap_sync.log
```

## Security Notes

- Do not commit `.sync_accounts.json` or any account token files under `.strava_tokens/`
- This repository intentionally ignores local config, tokens, logs, and runtime state
- Create your own Strava API application before using this project
