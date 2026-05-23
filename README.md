# Health Sync for Strava

Scheduled automation for syncing Onelap web activities to Strava across multiple account pairs on macOS or Ubuntu.

## Features

- Sync new Onelap web activities to Strava on a schedule
- Support multiple Onelap and Strava account pairs with isolated state
- Keep a separate versioned sync state for each account
- Deduplicate uploads with recent `record_id` history to tolerate out-of-order Onelap arrivals
- Store separate Strava OAuth tokens for each account in `.strava_tokens/`
- Archive successful FIT files per account under `uploaded/[username]/`
- Write a sibling `.txt` file for each failed upload with the error reason

## Project Files

- [`sync_onelap_to_strava.py`](./sync_onelap_to_strava.py): Logs into Onelap Web, downloads new FIT files, and uploads them to Strava
- [`upload_to_strava.py`](./upload_to_strava.py): Strava uploader with OAuth token refresh
- [`add_sync_account.py`](./add_sync_account.py): Validates a new OneLap account and inserts it into `.sync_accounts.json`
- [`authorize_strava_account.py`](./authorize_strava_account.py): Completes Strava OAuth for one configured account
- [`install_onelap_sync.sh`](./install_onelap_sync.sh): Installs the scheduled macOS `launchd` sync agent
- [`uninstall_onelap_sync.sh`](./uninstall_onelap_sync.sh): Removes the scheduled macOS `launchd` sync agent
- [`com.coffee.healthsync.onelap-sync.plist.template`](./com.coffee.healthsync.onelap-sync.plist.template): Template for the macOS scheduled sync agent
- [`install_onelap_sync_systemd.sh`](./install_onelap_sync_systemd.sh): Installs the scheduled Ubuntu `systemd` timer
- [`uninstall_onelap_sync_systemd.sh`](./uninstall_onelap_sync_systemd.sh): Removes the scheduled Ubuntu `systemd` timer
- [`health-sync-onelap.service.template`](./health-sync-onelap.service.template): Template for the Ubuntu `systemd` service
- [`health-sync-onelap.timer.template`](./health-sync-onelap.timer.template): Template for the Ubuntu `systemd` timer
- [`health-sync-onelap.logrotate.template`](./health-sync-onelap.logrotate.template): Template for Ubuntu log retention
- [`.sync_accounts.example.json`](./.sync_accounts.example.json): Example multi-account config for Onelap and Strava pairs

## Docs

- [`AGENTS.md`](./AGENTS.md): Project-level collaboration conventions
- [`docs/workflow.md`](./docs/workflow.md): Local-first development workflow
- [`docs/deployment-ubuntu.md`](./docs/deployment-ubuntu.md): Ubuntu deployment and operations guide
- [`docs/add-account.md`](./docs/add-account.md): Standard account onboarding flow

## Requirements

1. Python 3.8+
2. Either macOS with `launchd` or Ubuntu with `systemd`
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
- State files are versioned and automatically migrated when the schema changes
- The sync checks records from the most recent 3 days, or the latest 5 records if the last 3 days are empty
- Each account keeps the most recent 25 synced `record_id` values for deduplication
- Records explicitly rejected by Strava are permanently recorded in state and will never be retried
- Ubuntu installs a `logrotate` rule that keeps the last 7 daily log files
- Uploaded Strava activities use an empty description by default
- FIT downloads use OneLap's authenticated `fit_content/{base64(fitUrl)}` endpoint instead of the short-lived `durl`
- Successful uploads are archived to `uploaded/[username]/`
- Failed downloads stay under `.onelap_downloads/<account>/failed/`
- Archive and failure paths normalize OneLap file names so nested paths like `geo/.../*.fit` do not break error handling

For local testing without touching production state, you can point the script at a separate state file:

```bash
ONELAP_SYNC_STATE_PATH=.onelap_sync_state.local.json python3 sync_onelap_to_strava.py
```

## Manual Sync

Run a one-off sync from Onelap Web to Strava:

```bash
python3 sync_onelap_to_strava.py
```

## Add A New Account

If you have a local credential file like `account_info.txt`, you can validate and add the account with:

```bash
python3 add_sync_account.py account_info.txt
```

Then complete Strava authorization locally:

```bash
python3 authorize_strava_account.py YOUR_ACCOUNT_NAME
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

Install the scheduled Ubuntu sync timer:

```bash
./install_onelap_sync_systemd.sh
```

Remove it later if you do not need it:

```bash
./uninstall_onelap_sync_systemd.sh
```

For a headless Ubuntu server, the simplest setup is:

1. Copy the repository to the server.
2. Copy your local `.sync_accounts.json` and `.strava_tokens/` to the server.
3. Run `./install_onelap_sync_systemd.sh` over SSH.

Copying the existing `.strava_tokens/` is recommended because first-time Strava OAuth is much easier on your local machine than on a headless server.

## Useful Commands

```bash
launchctl print gui/$(id -u)/com.coffee.healthsync.onelap-sync
launchctl kickstart -k gui/$(id -u)/com.coffee.healthsync.onelap-sync
tail -f .onelap_sync.stdout.log
tail -f .onelap_sync.stderr.log
tail -f .onelap_sync.log
```

```bash
systemctl status health-sync-onelap.timer
systemctl list-timers health-sync-onelap.timer
journalctl -u health-sync-onelap.service -n 100 --no-pager
tail -f .onelap_sync.stdout.log
tail -f .onelap_sync.stderr.log
tail -f .onelap_sync.log
```

## Security Notes

- Do not commit `.sync_accounts.json` or any account token files under `.strava_tokens/`
- Do not commit temporary credential files such as `*_info.txt` or `*.secrets.txt`
- Delete temporary credential files after the account has been imported successfully
- This repository intentionally ignores local config, tokens, logs, and runtime state
- Create your own Strava API application before using this project
