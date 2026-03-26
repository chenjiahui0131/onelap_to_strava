#!/bin/zsh
set -euo pipefail

LABEL="com.coffee.healthsync.onelap-sync"
PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
LAUNCH_AGENTS_DIR="${HOME}/Library/LaunchAgents"
INSTALLED_PLIST="${LAUNCH_AGENTS_DIR}/${LABEL}.plist"

echo "Stopping LaunchAgent if it is loaded..."
launchctl bootout "gui/$(id -u)" "${INSTALLED_PLIST}" 2>/dev/null || true

echo "Removing installed LaunchAgent plist..."
rm -f "${INSTALLED_PLIST}"

echo "Removing local runtime files..."
rm -f "${PROJECT_DIR}/.onelap_sync.stdout.log"
rm -f "${PROJECT_DIR}/.onelap_sync.stderr.log"
rm -f "${PROJECT_DIR}/.onelap_sync.log"
rm -f "${PROJECT_DIR}/.onelap_sync_state.json"

echo "Onelap sync feature uninstalled."
echo "Kept in place:"
echo "  - ${PROJECT_DIR}/sync_onelap_to_strava.py"
echo "  - ${PROJECT_DIR}/.sync_accounts.json"
echo "  - any files already downloaded in .onelap_downloads"
