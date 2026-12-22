#!/usr/bin/env bash
# Update Homelab Monitor from the latest GitHub release.
# Run as root on the machine that hosts the app:
#   update
#   bash update.sh

set -euo pipefail

APP_NAME="Homelab Monitor"
SERVICE_NAME="homelab-monitor"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

detect_install_dir() {
  if [[ -n "${HOMELAB_INSTALL_DIR:-}" && -f "${HOMELAB_INSTALL_DIR}/VERSION" ]]; then
    printf '%s\n' "$HOMELAB_INSTALL_DIR"
    return
  fi
  if [[ -f /opt/homelab-monitor/VERSION ]]; then
    printf '%s\n' "/opt/homelab-monitor"
    return
  fi
  if [[ -f "$SCRIPT_DIR/VERSION" ]]; then
    printf '%s\n' "$SCRIPT_DIR"
    return
  fi
  echo "Could not find a Homelab Monitor install directory." >&2
  exit 1
}

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run the update command as root." >&2
  exit 1
fi

INSTALL_DIR="$(detect_install_dir)"
PYTHON_BIN="$INSTALL_DIR/.venv/bin/python"
if [[ ! -x "$PYTHON_BIN" ]]; then
  PYTHON_BIN="$(command -v python3)"
fi

echo "Checking GitHub for a newer ${APP_NAME} release..."
"$PYTHON_BIN" - "$INSTALL_DIR" <<'PY'
import json
import sys
from pathlib import Path

install_dir = Path(sys.argv[1])
sys.path.insert(0, str(install_dir))
from app.update import apply_update, check_for_update

status = check_for_update(force=True)
print(json.dumps(status, indent=2))
if not status.get("checked"):
    raise SystemExit(status.get("detail") or "Update check failed.")
if not status.get("update_available"):
    print(f"{status.get('current_version')} is already the latest release.")
    raise SystemExit(10)
result = apply_update()
print(json.dumps(result, indent=2))
PY
status=$?
if [[ "$status" -eq 10 ]]; then
  exit 0
fi
if [[ "$status" -ne 0 ]]; then
  exit "$status"
fi

if [[ -x "$INSTALL_DIR/.venv/bin/pip" && -f "$INSTALL_DIR/requirements.txt" ]]; then
  "$INSTALL_DIR/.venv/bin/pip" install -r "$INSTALL_DIR/requirements.txt"
fi

if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files "${SERVICE_NAME}.service" >/dev/null 2>&1; then
  systemctl restart "${SERVICE_NAME}.service"
  echo "${APP_NAME} was updated and restarted."
else
  echo "${APP_NAME} files were updated. Restart the service to finish."
fi
