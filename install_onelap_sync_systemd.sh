#!/usr/bin/env bash
set -euo pipefail

LABEL="health-sync-onelap"
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
SERVICE_TEMPLATE="${PROJECT_DIR}/${LABEL}.service.template"
TIMER_TEMPLATE="${PROJECT_DIR}/${LABEL}.timer.template"
LOGROTATE_TEMPLATE="${PROJECT_DIR}/${LABEL}.logrotate.template"
SYNC_ACCOUNTS_PATH="${PROJECT_DIR}/.sync_accounts.json"
PYTHON3_BIN="$(command -v python3)"
RUN_AS_USER="${SUDO_USER:-$USER}"
SYSTEMD_DIR="/etc/systemd/system"
SERVICE_PATH="${SYSTEMD_DIR}/${LABEL}.service"
TIMER_PATH="${SYSTEMD_DIR}/${LABEL}.timer"
LOGROTATE_PATH="/etc/logrotate.d/${LABEL}"

if [[ ! -f "${SERVICE_TEMPLATE}" ]]; then
  echo "Missing service template: ${SERVICE_TEMPLATE}" >&2
  exit 1
fi

if [[ ! -f "${TIMER_TEMPLATE}" ]]; then
  echo "Missing timer template: ${TIMER_TEMPLATE}" >&2
  exit 1
fi

if [[ ! -f "${LOGROTATE_TEMPLATE}" ]]; then
  echo "Missing logrotate template: ${LOGROTATE_TEMPLATE}" >&2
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

if [[ "${EUID}" -ne 0 ]]; then
  if command -v sudo >/dev/null 2>&1; then
    exec sudo bash "$0" "$@"
  fi
  echo "Please run this script as root or install sudo first." >&2
  exit 1
fi

START_INTERVAL="$(SYNC_ACCOUNTS_PATH="${SYNC_ACCOUNTS_PATH}" /usr/bin/python3 - <<'PY'
import json
import os
from pathlib import Path

sync_accounts_path = Path(os.environ["SYNC_ACCOUNTS_PATH"])
config = json.loads(sync_accounts_path.read_text(encoding="utf-8"))
minutes = int(config.get("poll_interval_minutes", 60))
print(f"{max(minutes, 1)}min")
PY
)"

echo "Installing systemd service unit..."
sed \
  -e "s|__RUN_AS_USER__|${RUN_AS_USER}|g" \
  -e "s|__PYTHON3__|${PYTHON3_BIN}|g" \
  -e "s|__PROJECT_DIR__|${PROJECT_DIR}|g" \
  "${SERVICE_TEMPLATE}" > "${SERVICE_PATH}"

echo "Installing systemd timer unit..."
sed \
  -e "s|__ON_UNIT_ACTIVE_SEC__|${START_INTERVAL}|g" \
  "${TIMER_TEMPLATE}" > "${TIMER_PATH}"

echo "Installing logrotate config..."
sed \
  -e "s|__PROJECT_DIR__|${PROJECT_DIR}|g" \
  "${LOGROTATE_TEMPLATE}" > "${LOGROTATE_PATH}"

chmod 644 "${SERVICE_PATH}" "${TIMER_PATH}" "${LOGROTATE_PATH}"

echo "Reloading systemd..."
systemctl daemon-reload

echo "Enabling and starting timer..."
systemctl enable --now "${LABEL}.timer"

echo "Running a one-off sync immediately..."
systemctl start "${LABEL}.service"

echo "Installed and started: ${LABEL}.timer"
echo "Useful commands:"
echo "  systemctl status ${LABEL}.timer"
echo "  systemctl list-timers ${LABEL}.timer"
echo "  journalctl -u ${LABEL}.service -n 100 --no-pager"
echo "  sudo logrotate -f ${LOGROTATE_PATH}"
echo "  tail -f ${PROJECT_DIR}/.onelap_sync.stdout.log"
echo "  tail -f ${PROJECT_DIR}/.onelap_sync.stderr.log"
