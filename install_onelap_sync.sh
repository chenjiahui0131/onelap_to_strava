#!/bin/zsh
set -euo pipefail

LABEL="com.coffee.healthsync.onelap-sync"
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
TEMPLATE_PLIST="${PROJECT_DIR}/${LABEL}.plist.template"
LAUNCH_AGENTS_DIR="${HOME}/Library/LaunchAgents"
INSTALLED_PLIST="${LAUNCH_AGENTS_DIR}/${LABEL}.plist"
GUI_DOMAIN="gui/$(id -u)"
PYTHON3_BIN="$(command -v python3)"
SYNC_ACCOUNTS_PATH="${PROJECT_DIR}/.sync_accounts.json"

if [[ ! -f "${TEMPLATE_PLIST}" ]]; then
  echo "Missing plist template: ${TEMPLATE_PLIST}" >&2
  exit 1
fi

if [[ ! -f "${SYNC_ACCOUNTS_PATH}" ]]; then
  echo "Missing config file: ${SYNC_ACCOUNTS_PATH}" >&2
  echo "Copy .sync_accounts.example.json to .sync_accounts.json and fill in your credentials first." >&2
  exit 1
fi

if [[ -z "${PYTHON3_BIN}" ]]; then
  echo "python3 not found in PATH" >&2
  exit 1
fi

echo "Creating LaunchAgents directory if needed..."
mkdir -p "${LAUNCH_AGENTS_DIR}"

START_INTERVAL="$(SYNC_ACCOUNTS_PATH="${SYNC_ACCOUNTS_PATH}" /usr/bin/python3 - <<'PY'
import json
import os
from pathlib import Path
sync_accounts_path = Path(os.environ["SYNC_ACCOUNTS_PATH"])
config = json.loads(sync_accounts_path.read_text(encoding="utf-8"))
minutes = int(config.get("poll_interval_minutes", 15))
print(max(minutes, 1) * 60)
PY
)"

echo "Stopping old LaunchAgent if it exists..."
launchctl bootout "${GUI_DOMAIN}" "${INSTALLED_PLIST}" 2>/dev/null || true

echo "Installing plist..."
sed \
  -e "s|__PYTHON3__|${PYTHON3_BIN}|g" \
  -e "s|__PROJECT_DIR__|${PROJECT_DIR}|g" \
  -e "s|__START_INTERVAL__|${START_INTERVAL}|g" \
  "${TEMPLATE_PLIST}" > "${INSTALLED_PLIST}"
chmod 644 "${INSTALLED_PLIST}"

echo "Loading LaunchAgent..."
launchctl bootstrap "${GUI_DOMAIN}" "${INSTALLED_PLIST}"

echo "Installed and loaded: ${LABEL}"
echo "Useful commands:"
echo "  launchctl print ${GUI_DOMAIN}/${LABEL}"
echo "  launchctl kickstart -k ${GUI_DOMAIN}/${LABEL}"
echo "  tail -f ${PROJECT_DIR}/.onelap_sync.stdout.log"
echo "  tail -f ${PROJECT_DIR}/.onelap_sync.stderr.log"
