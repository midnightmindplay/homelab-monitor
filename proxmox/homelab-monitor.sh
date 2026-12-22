#!/usr/bin/env bash
# Homelab Monitor Proxmox VE helper script
# Author: midnightmindplay
# Github: https://github.com/midnightmindplay/homelab-monitor
#
# Run as root on the Proxmox VE host:
#   bash proxmox/homelab-monitor.sh
#
# This creates an Ubuntu 24.04 LXC, downloads the OS template and project
# files, installs Homelab Monitor, and starts the boot service.

set -euo pipefail

APP_NAME="Homelab Monitor"
GITHUB_USER="midnightmindplay"
GITHUB_REPO="homelab-monitor"
DEFAULT_REPO_URL="https://github.com/${GITHUB_USER}/${GITHUB_REPO}.git"
DEFAULT_HOSTNAME="homelab-monitor"
DEFAULT_CORES="2"
DEFAULT_MEMORY="2048"
DEFAULT_SWAP="512"
DEFAULT_DISK="8"
DEFAULT_BRIDGE="vmbr0"
DEFAULT_PORT="8000"
TEMPLATE_STORAGE="${TEMPLATE_STORAGE:-local}"

prompt() {
  local label="$1"
  local default="$2"
  local value=""
  if [[ "${HOMELAB_NONINTERACTIVE:-0}" == "1" ]]; then
    printf '%s\n' "$default"
    return
  fi
  read -r -p "$label [$default]: " value || true
  if [[ -z "$value" ]]; then
    printf '%s\n' "$default"
  else
    printf '%s\n' "$value"
  fi
}

prompt_secret() {
  local label="$1"
  local value=""
  if [[ "${HOMELAB_NONINTERACTIVE:-0}" == "1" ]]; then
    printf '%s\n' "${CT_PASSWORD:-}"
    return
  fi
  read -r -s -p "$label: " value || true
  echo >&2
  printf '%s\n' "$value"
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

die() {
  echo "$*" >&2
  exit 1
}

require_proxmox_host() {
  if [[ "$(id -u)" -ne 0 ]]; then
    die "Run this helper as root on the Proxmox VE host."
  fi
  command -v pct >/dev/null 2>&1 || die "pct was not found. Run this script on the Proxmox VE host."
  command -v pveam >/dev/null 2>&1 || die "pveam was not found. Run this script on the Proxmox VE host."
  command -v pvesm >/dev/null 2>&1 || die "pvesm was not found. Run this script on the Proxmox VE host."
}

next_ctid() {
  local id=100
  while pct status "$id" >/dev/null 2>&1; do
    id=$((id + 1))
  done
  printf '%s\n' "$id"
}

default_storage() {
  local storage
  storage="$(pvesm status -content rootdir 2>/dev/null | awk 'NR>1 && $3=="active" {print $1; exit}')"
  if [[ -z "$storage" ]]; then
    storage="$(pvesm status 2>/dev/null | awk 'NR>1 && $3=="active" {print $1; exit}')"
  fi
  printf '%s\n' "${storage:-local-lvm}"
}

find_local_template() {
  pveam list "$TEMPLATE_STORAGE" 2>/dev/null | awk '
    $1 ~ /ubuntu-24\.04-standard_.*_amd64\.tar\./ { print $1; exit }
  '
}

download_template() {
  local available local_template
  echo "Checking Ubuntu 24.04 LXC template on ${TEMPLATE_STORAGE}..." >&2
  pveam update >/dev/null
  local_template="$(find_local_template || true)"
  if [[ -n "$local_template" ]]; then
    printf '%s\n' "$local_template"
    return
  fi
  available="$(pveam available --section system | awk '/ubuntu-24.04-standard/ && /amd64/ {print $2}' | tail -n 1)"
  [[ -n "$available" ]] || die "No Ubuntu 24.04 amd64 LXC template is available from Proxmox."
  echo "Downloading ${available}..." >&2
  pveam download "$TEMPLATE_STORAGE" "$available" >&2
  local_template="$(find_local_template || true)"
  [[ -n "$local_template" ]] || die "The Ubuntu template downloaded, but it was not found on ${TEMPLATE_STORAGE}."
  printf '%s\n' "$local_template"
}

wait_for_network() {
  local ctid="$1"
  local tries=30
  local ip=""
  while (( tries > 0 )); do
    ip="$(pct exec "$ctid" -- hostname -I 2>/dev/null | awk '{print $1}')"
    if [[ -n "$ip" ]] && pct exec "$ctid" -- bash -lc 'getent hosts archive.ubuntu.com >/dev/null'; then
      printf '%s\n' "$ip"
      return
    fi
    sleep 2
    tries=$((tries - 1))
  done
  die "Container ${ctid} started, but it did not get network access."
}

copy_source_into_container() {
  local ctid="$1"
  local repo_url="$2"
  local source_dir="${HOMELAB_SOURCE_DIR:-}"
  local token="${GITHUB_TOKEN:-}"
  local clone_url="$repo_url"

  pct exec "$ctid" -- bash -lc 'export DEBIAN_FRONTEND=noninteractive; apt-get update -y && apt-get install -y --no-install-recommends git ca-certificates curl tar'

  if [[ -n "$source_dir" ]]; then
    [[ -f "$source_dir/install.sh" && -f "$source_dir/app/main.py" ]] || die "HOMELAB_SOURCE_DIR does not contain a Homelab Monitor source tree."
    echo "Copying local source from ${source_dir}..." >&2
    tar -C "$source_dir" \
      --exclude '.git' \
      --exclude '.venv' \
      --exclude 'reports' \
      --exclude '__pycache__' \
      --exclude 'data/homelab.db' \
      --exclude 'data/homelab.db-wal' \
      --exclude 'data/homelab.db-shm' \
      --exclude 'data/homelab.db-journal' \
      -czf - . | pct exec "$ctid" -- bash -lc 'mkdir -p /root/homelab-monitor && tar -C /root/homelab-monitor -xzf -'
    return
  fi

  if [[ -n "$token" ]]; then
    clone_url="https://${token}@github.com/${GITHUB_USER}/${GITHUB_REPO}.git"
  fi

  echo "Cloning ${repo_url}..." >&2
  if ! pct exec "$ctid" -- git clone --depth 1 "$clone_url" /root/homelab-monitor; then
    die "Could not clone the repository. If it is private, rerun with GITHUB_TOKEN set, or set HOMELAB_SOURCE_DIR to a local copy."
  fi
}

main() {
  require_proxmox_host

  echo "${APP_NAME} Proxmox VE helper"
  echo "Author: ${GITHUB_USER}"
  echo "This creates an LXC, downloads the needed components, and installs the app."
  echo

  local ctid hostname_value storage bridge cores memory swap disk password ip_mode ip_cidr gateway port repo_url
  ctid="$(prompt "Container ID" "${CTID:-$(next_ctid)}")"
  hostname_value="$(prompt "Hostname" "${CT_HOSTNAME:-$DEFAULT_HOSTNAME}")"
  storage="$(prompt "Container storage" "${CT_STORAGE:-$(default_storage)}")"
  bridge="$(prompt "Network bridge" "${CT_BRIDGE:-$DEFAULT_BRIDGE}")"
  cores="$(prompt "CPU cores" "${CT_CORES:-$DEFAULT_CORES}")"
  memory="$(prompt "Memory MB" "${CT_MEMORY:-$DEFAULT_MEMORY}")"
  swap="$(prompt "Swap MB" "${CT_SWAP:-$DEFAULT_SWAP}")"
  disk="$(prompt "Disk GB" "${CT_DISK:-$DEFAULT_DISK}")"
  port="$(prompt "HTTP port" "${HOMELAB_PORT:-$DEFAULT_PORT}")"
  repo_url="$(prompt "Git repository" "${HOMELAB_REPO_URL:-$DEFAULT_REPO_URL}")"
  ip_mode="$(prompt "Network mode, dhcp or static" "${CT_IP_MODE:-dhcp}")"

  ip_cidr=""
  gateway=""
  if [[ "$ip_mode" == "static" ]]; then
    ip_cidr="$(prompt "Static address with CIDR" "${CT_IP:-192.168.1.253/24}")"
    gateway="$(prompt "Gateway" "${CT_GW:-192.168.1.1}")"
  fi

  password="$(prompt_secret "Container root password")"
  if [[ -z "$password" ]]; then
    die "A container root password is required."
  fi

  if pct status "$ctid" >/dev/null 2>&1; then
    die "Container ID ${ctid} already exists."
  fi

  local template
  template="$(download_template)"
  echo "Using template ${template}" >&2

  local net0="name=eth0,bridge=${bridge},firewall=1,ip=dhcp,type=veth"
  if [[ "$ip_mode" == "static" ]]; then
    net0="name=eth0,bridge=${bridge},firewall=1,gw=${gateway},ip=${ip_cidr},type=veth"
  fi

  echo "Creating container ${ctid}..."
  pct create "$ctid" "$template" \
    --hostname "$hostname_value" \
    --storage "$storage" \
    --rootfs "${storage}:${disk}" \
    --memory "$memory" \
    --swap "$swap" \
    --cores "$cores" \
    --net0 "$net0" \
    --unprivileged 1 \
    --features nesting=1 \
    --onboot 1 \
    --ostype ubuntu

  echo "Starting container ${ctid}..."
  pct start "$ctid"
  printf 'root:%s\n' "$password" | pct exec "$ctid" -- chpasswd

  local ip
  ip="$(wait_for_network "$ctid")"
  echo "Container address: ${ip}"

  copy_source_into_container "$ctid" "$repo_url"

  echo "Installing ${APP_NAME}..."
  pct exec "$ctid" -- bash -lc "HOMELAB_NONINTERACTIVE=1 HOMELAB_HOSTNAME='${hostname_value}' HOMELAB_INSTALL_DIR=/opt/homelab-monitor HOMELAB_PORT='${port}' HOMELAB_BIND=0.0.0.0 HOMELAB_COPY_DB=0 HOMELAB_RELOAD=0 HOMELAB_START=1 bash /root/homelab-monitor/install.sh"

  echo
  echo "${APP_NAME} is installed in container ${ctid}."
  echo "Open http://${ip}:${port} in a browser on the network."
  echo "The first visit asks you to create the first admin account."
  echo "Created by GitHub user ${GITHUB_USER}."
}

main "$@"
