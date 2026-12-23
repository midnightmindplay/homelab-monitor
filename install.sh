#!/usr/bin/env bash
# Homelab Monitor installer for an Ubuntu/Debian LXC container.
# Run as root inside the container:
#   bash install.sh
#
# Non-interactive example:
#   HOMELAB_NONINTERACTIVE=1 HOMELAB_HOSTNAME=homelab HOMELAB_PORT=8000 bash install.sh

set -euo pipefail

APP_NAME="Homelab Monitor"
SERVICE_NAME="homelab-monitor"
DEFAULT_HOSTNAME="homelab"
DEFAULT_DIR="/opt/homelab-monitor"
DEFAULT_PORT="8000"
DEFAULT_BIND="0.0.0.0"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_DIR="${HOMELAB_SOURCE_DIR:-$SCRIPT_DIR}"

prompt() {
  local label="$1"
  local default="$2"
  local value=""
  if [[ "${HOMELAB_NONINTERACTIVE:-0}" == "1" ]]; then
    printf '%s\n' "$default"
    return
  fi
  read -r -p "$label [$default]: " value || true
  if [[ -z "${value}" ]]; then
    printf '%s\n' "$default"
  else
    printf '%s\n' "$value"
  fi
}

prompt_yes_no() {
  local label="$1"
  local default="$2"
  local value=""
  if [[ "${HOMELAB_NONINTERACTIVE:-0}" == "1" ]]; then
    [[ "$default" == "Y" || "$default" == "y" ]]
    return
  fi
  read -r -p "$label [$default]: " value || true
  value="${value:-$default}"
  [[ "$value" == "Y" || "$value" == "y" || "$value" == "yes" ]]
}

require_root() {
  if [[ "$(id -u)" -ne 0 ]]; then
    echo "Run this installer as root inside the LXC container." >&2
    exit 1
  fi
}

require_source() {
  local missing=0
  for path in app/main.py app/helpdoc.py app/update.py requirements.txt VERSION update.sh; do
    if [[ ! -e "$SOURCE_DIR/$path" ]]; then
      echo "Missing $SOURCE_DIR/$path" >&2
      missing=1
    fi
  done
  if [[ "$missing" -ne 0 ]]; then
    echo "Run install.sh from a complete Homelab Monitor source tree." >&2
    exit 1
  fi
}

detect_os() {
  if [[ -f /etc/os-release ]]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    case "${ID:-}" in
      ubuntu|debian) return 0 ;;
    esac
  fi
  echo "This installer supports Ubuntu or Debian LXC containers." >&2
  exit 1
}

install_packages() {
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -y
  apt-get install -y --no-install-recommends \
    python3 \
    python3-venv \
    python3-pip \
    iputils-ping \
    iproute2 \
    rsync \
    ca-certificates \
    curl
}

set_hostname_if_needed() {
  local wanted="$1"
  local current
  current="$(hostname || true)"
  if [[ -n "$wanted" && "$wanted" != "$current" ]]; then
    hostnamectl set-hostname "$wanted" || hostname "$wanted"
    if grep -qE '^127\.0\.1\.1[[:space:]]' /etc/hosts; then
      sed -i -E "s/^127\\.0\\.1\\.1[[:space:]].*/127.0.1.1 ${wanted}/" /etc/hosts
    else
      printf '127.0.1.1 %s\n' "$wanted" >> /etc/hosts
    fi
    echo "$wanted" > /etc/hostname
  fi
}

copy_application() {
  local dest="$1"
  mkdir -p "$dest" "$dest/data"
  if command -v rsync >/dev/null 2>&1; then
    rsync -a --delete \
      --exclude '.git/' \
      --exclude '.venv/' \
      --exclude '__pycache__/' \
      --exclude 'reports/' \
      --exclude 'data/*.db' \
      --exclude 'data/*.db-wal' \
      --exclude 'data/*.db-shm' \
      --exclude 'data/*.db-journal' \
      "$SOURCE_DIR/" "$dest/"
  else
    tar -C "$SOURCE_DIR" \
      --exclude '.git' \
      --exclude '.venv' \
      --exclude '__pycache__' \
      --exclude 'reports' \
      --exclude 'data/homelab.db' \
      --exclude 'data/homelab.db-wal' \
      --exclude 'data/homelab.db-shm' \
      --exclude 'data/homelab.db-journal' \
      -cf - . | tar -C "$dest" -xf -
  fi
  mkdir -p "$dest/data"
  touch "$dest/data/.gitkeep"
}

maybe_copy_database() {
  local dest="$1"
  if [[ ! -f "$SOURCE_DIR/data/homelab.db" ]]; then
    return
  fi
  local copy_default="N"
  if [[ "${HOMELAB_COPY_DB:-0}" == "1" ]]; then
    copy_default="Y"
  fi
  if prompt_yes_no "Copy the existing inventory database from this source tree?" "$copy_default"; then
    cp -a "$SOURCE_DIR/data/homelab.db" "$dest/data/homelab.db"
    chmod 600 "$dest/data/homelab.db"
    echo "Copied existing inventory database."
  fi
}

create_venv() {
  local dest="$1"
  python3 -m venv "$dest/.venv"
  "$dest/.venv/bin/pip" install --upgrade pip
  "$dest/.venv/bin/pip" install -r "$dest/requirements.txt"
}

enable_ping() {
  mkdir -p /etc/sysctl.d
  cat > /etc/sysctl.d/99-homelab-monitor-ping.conf <<'EOF'
net.ipv4.ping_group_range = 0 2147483647
EOF
  sysctl --system >/dev/null 2>&1 || sysctl -p /etc/sysctl.d/99-homelab-monitor-ping.conf >/dev/null 2>&1 || true
}

write_service() {
  local dest="$1"
  local bind="$2"
  local port="$3"
  local reload_flag="$4"
  cat > "/etc/systemd/system/${SERVICE_NAME}.service" <<EOF
[Unit]
Description=${APP_NAME}
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=${dest}
Environment=HOMELAB_PORT=${port}
ExecStart=${dest}/.venv/bin/uvicorn app.main:app --host ${bind} --port ${port}${reload_flag}
Restart=on-failure
RestartSec=3
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=full
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
RestrictSUIDSGID=true
LockPersonality=true
RestrictRealtime=true

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable "${SERVICE_NAME}.service"
  install -m 755 "$dest/update.sh" /usr/local/sbin/update
}

open_firewall() {
  local port="$1"
  if command -v ufw >/dev/null 2>&1 && ufw status | grep -qi 'Status: active'; then
    ufw allow "${port}/tcp"
  fi
}

print_access() {
  local port="$1"
  local hostname_value
  hostname_value="$(hostname)"
  echo
  echo "${APP_NAME} is installed."
  echo "Open it in a browser on this container:"
  echo "  http://127.0.0.1:${port}"
  echo "From another computer on the network:"
  local addr
  while read -r addr; do
    [[ -n "$addr" ]] && echo "  http://${addr}:${port}"
  done < <(hostname -I 2>/dev/null | tr ' ' '\n' | awk 'NF')
  echo "  http://${hostname_value}:${port}"
  echo
  echo "The first visit asks you to create the first admin account."
  echo "Service commands:"
  echo "  systemctl status ${SERVICE_NAME}"
  echo "  systemctl restart ${SERVICE_NAME}"
  echo "  update"
}

main() {
  require_root
  require_source
  detect_os

  echo "${APP_NAME} LXC installer"
  echo "This installs Python, the application, and a boot service."
  echo

  local hostname_value install_dir port bind reload_flag=""
  hostname_value="$(prompt "Container hostname" "${HOMELAB_HOSTNAME:-$DEFAULT_HOSTNAME}")"
  install_dir="$(prompt "Install directory" "${HOMELAB_INSTALL_DIR:-$DEFAULT_DIR}")"
  port="$(prompt "HTTP port" "${HOMELAB_PORT:-$DEFAULT_PORT}")"
  bind="$(prompt "Listen address" "${HOMELAB_BIND:-$DEFAULT_BIND}")"

  if ! [[ "$port" =~ ^[0-9]+$ ]] || (( port < 1 || port > 65535 )); then
    echo "Port must be a number from 1 to 65535." >&2
    exit 1
  fi

  local reload_default="N"
  if [[ "${HOMELAB_RELOAD:-0}" == "1" ]]; then
    reload_default="Y"
  fi
  if prompt_yes_no "Enable auto-reload for development?" "$reload_default"; then
    reload_flag=" --reload"
  fi

  echo
  echo "Installing packages..."
  install_packages
  if ! command -v rsync >/dev/null 2>&1; then
    apt-get install -y --no-install-recommends rsync
  fi

  echo "Setting hostname to ${hostname_value}..."
  set_hostname_if_needed "$hostname_value"

  echo "Copying application files to ${install_dir}..."
  copy_application "$install_dir"
  maybe_copy_database "$install_dir"

  echo "Creating Python environment..."
  create_venv "$install_dir"
  enable_ping
  chmod 700 "$install_dir/data"

  echo "Installing systemd service..."
  write_service "$install_dir" "$bind" "$port" "$reload_flag"
  open_firewall "$port"

  local start_default="Y"
  if [[ "${HOMELAB_START:-1}" == "0" ]]; then
    start_default="N"
  fi
  if prompt_yes_no "Start ${APP_NAME} now?" "$start_default"; then
    systemctl restart "${SERVICE_NAME}.service"
    sleep 1
    if curl -fsS "http://127.0.0.1:${port}/api/health" >/dev/null; then
      echo "Health check passed."
    else
      echo "The service started, but the health check did not succeed yet." >&2
      systemctl --no-pager --full status "${SERVICE_NAME}.service" || true
    fi
  fi

  print_access "$port"
}

main "$@"
