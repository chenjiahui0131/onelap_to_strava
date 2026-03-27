#!/usr/bin/env bash
set -euo pipefail

LABEL="health-sync-onelap"
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
SERVICE_PATH="/etc/systemd/system/${LABEL}.service"
TIMER_PATH="/etc/systemd/system/${LABEL}.timer"
LOGROTATE_PATH="/etc/logrotate.d/${LABEL}"

if [[ "${EUID}" -ne 0 ]]; then
  if command -v sudo >/dev/null 2>&1; then
    exec sudo bash "$0" "$@"
  fi
  echo "Please run this script as root or install sudo first." >&2
  exit 1
fi

echo "Stopping and disabling timer if it exists..."
systemctl disable --now "${LABEL}.timer" 2>/dev/null || true

echo "Removing systemd units..."
rm -f "${SERVICE_PATH}" "${TIMER_PATH}"

echo "Removing logrotate config..."
rm -f "${LOGROTATE_PATH}"

echo "Reloading systemd..."
systemctl daemon-reload

echo "Removing local runtime files..."
rm -f "${PROJECT_DIR}/.onelap_sync.stdout.log"
rm -f "${PROJECT_DIR}/.onelap_sync.stderr.log"
rm -f "${PROJECT_DIR}/.onelap_sync.log"
rm -f "${PROJECT_DIR}/.onelap_sync_state.json"

echo "Onelap sync feature uninstalled from systemd."
echo "Kept in place:"
echo "  - ${PROJECT_DIR}/sync_onelap_to_strava.py"
echo "  - ${PROJECT_DIR}/.sync_accounts.json"
echo "  - any files already downloaded in .onelap_downloads"
