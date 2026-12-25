#!/usr/bin/env bash
# StreamCore zero-touch VPS bootstrap. Domain is read from /dev/tty.
# Usage: curl -fsSL https://raw.githubusercontent.com/hazhanhasani/obs-/main/install.sh | sudo bash
set -Eeuo pipefail
umask 077

REPO_URL="https://github.com/hazhanhasani/obs-.git"
APP_DIR="/opt/streamcore"
ENV_FILE="$APP_DIR/.env"
BACKUP_ROOT="/var/backups/streamcore"

# No terminal clearing, artificial delays, or animation in redirected logs.
UI_STAGE=0
UI_TOTAL=8
UI_LABEL=""
UI_START=0
UI_COLOR=0
if [[ -t 1 && "${TERM:-dumb}" != dumb && -z "${NO_COLOR:-}" ]]; then UI_COLOR=1; fi
paint() {
  local color="$1"; shift
  if (( UI_COLOR )); then printf '\033[%sm%s\033[0m' "$color" "$*"; else printf '%s' "$*"; fi
}
info() { printf '  %s %s\n' "$(paint '36' '•')" "$*"; }
die() {
  printf '\n%s %s\n' "$(paint '1;31' '[ERROR]')" "$*" >&2
  if [[ -n "$UI_LABEL" ]]; then printf '  Stage %s/%s: %s\n' "$UI_STAGE" "$UI_TOTAL" "$UI_LABEL" >&2; fi
  exit 1
}
banner() {
  printf '\n'
  paint '1;36' '╭────────────────────────────────────────────╮'; printf '\n'
  paint '1;36' '│  STREAMCORE                                │'; printf '\n'
  paint '36'   '│  SERVER-SIDE LIVE STUDIO                   │'; printf '\n'
  paint '1;36' '╰────────────────────────────────────────────╯'; printf '\n'
  printf '  Ubuntu setup  ·  Docker / FFmpeg / MediaMTX\n'
  printf '  No paid services. Existing data stays in place.\n\n'
}
stage() {
  UI_STAGE=$((UI_STAGE+1)); UI_LABEL="$*"; UI_START=$SECONDS
  local bar="" i
  for ((i=1;i<=UI_TOTAL;i++)); do
    if ((i<UI_STAGE)); then bar+="="; elif ((i==UI_STAGE)); then bar+=">"; else bar+="."; fi
  done
  printf '\n%s  %s  %s\n' "$(paint '1;36' "[$UI_STAGE/$UI_TOTAL]")" "$(paint '36' "[$bar]")" "$(paint '1' "$UI_LABEL")"
}
stage_done() {
  printf '  %s  %ss\n' "$(paint '1;32' 'OK')" "$((SECONDS-UI_START))"
}
preview_install() {
  banner
  local label
  for label in "System prerequisites" "Domain & network" "Docker engine" "Existing installation safety" "Verified source" "Private configuration" "Build & launch" "HTTPS & health"; do
    stage "$label"
    info "Preview only — no action taken"
  done
  printf '\n%s\n' "PREVIEW COMPLETE — nothing installed or changed."
}

valid_domain() {
  local domain="$1" label
  [[ "$domain" == *.* && "$domain" =~ ^[a-z0-9.-]+$ ]] || return 1
  [[ "$domain" != *..* && "$domain" != .* && "$domain" != *. ]] || return 1
  [[ "$domain" != *.local && "$domain" != *.invalid && "$domain" != *.test && "$domain" != *.example ]] || return 1
  [[ $(printf '%s' "$domain" | wc -c) -le 253 ]] || return 1
  local IFS='.'
  read -r -a labels <<< "$domain"
  for label in "${labels[@]}"; do
    [[ "$label" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?$ ]] || return 1
    [[ $(printf '%s' "$label" | wc -c) -le 63 ]] || return 1
  done
}

env_value() {
  local key="$1"
  [[ -f "$ENV_FILE" ]] || return 0
  case "$key" in STREAM_DOMAIN|ADMIN_USERNAME|ADMIN_PASSWORD|SESSION_SECRET) ;; *) return 1 ;; esac
  sed -n "s/^$key=//p" "$ENV_FILE" | head -n 1
}

get_domain() {
  local default="$1" input=""
  [[ -r /dev/tty ]] || die "Interactive SSH terminal unavailable. Use --domain YOUR_DOMAIN instead."
  while :; do
    printf 'Enter domain%s: ' "$(test -n "$default" && printf ' [%s]' "$default" || true)" > /dev/tty
    if ! IFS= read -r -t 90 input < /dev/tty; then
      die "Terminal input timeout (90 seconds). Re-run with --domain YOUR_DOMAIN."
    fi
    input="$(printf '%s' "$input" | tr -d '\r' | tr '[:upper:]' '[:lower:]')"
    input="${input%.}"
    [[ -n "$input" ]] || input="$default"
    if valid_domain "$input"; then
      DOMAIN_INPUT="$input"
      info "Domain accepted: $DOMAIN_INPUT"
      return 0
    fi
    printf 'Invalid domain. Use a public DNS hostname without protocol/path.\n' > /dev/tty
  done
}

parse_domain_arg() {
  DOMAIN_CLI="${STREAMCORE_DOMAIN:-}"
  INSTALL_REF=""
  INSTALL_PREVIEW=0
  INSTALL_UPDATE_CHANNEL=""
  while [[ "$#" -gt 0 ]]; do
    case "$1" in
      --domain|-d)
        [[ "$#" -ge 2 && -n "$2" ]] || die "Missing value for --domain"
        DOMAIN_CLI="$2"
        shift 2
        ;;
      --ref)
        [[ "$#" -ge 2 && "$2" =~ ^[0-9a-f]{40}$ ]] || die "--ref must be a complete lowercase Git commit SHA (40 hex characters)."
        INSTALL_REF="$2"; shift 2 ;;
      --updates)
        [[ "$#" -ge 2 && ("$2" == stable || "$2" == alpha) ]] || die "--updates requires stable or alpha."
        INSTALL_UPDATE_CHANNEL="$2"; shift 2 ;;
      --preview) INSTALL_PREVIEW=1; shift ;;
      --help|-h)
        printf 'Usage: bash install.sh [--domain YOUR_DOMAIN] [--ref COMMIT_SHA] [--updates stable|alpha] [--preview]\n'
        exit 0
        ;;
      *) die "Unknown option: $1" ;;
    esac
  done
  if [[ -n "$DOMAIN_CLI" ]]; then
    DOMAIN_CLI="$(printf '%s' "$DOMAIN_CLI" | tr -d '\r' | tr '[:upper:]' '[:lower:]')"
    DOMAIN_CLI="${DOMAIN_CLI%.}"
    valid_domain "$DOMAIN_CLI" || die "Invalid domain: use a public DNS hostname."
  fi
}

prerequisites() {
  [[ $(id -u) -eq 0 ]] || die "Run this installer using sudo or as root."
  [[ -f /etc/os-release ]] || die "Ubuntu Linux is required."
  # shellcheck disable=SC1091
  . /etc/os-release
  [[ "$ID" == ubuntu ]] || die "This installer requires Ubuntu Linux."
  local major
  major="$(printf '%s' "$VERSION_ID" | cut -d. -f1)"
  [[ "$major" =~ ^[0-9]+$ && "$major" -ge 22 ]] || die "Ubuntu 22.04 or newer required."
  [[ -d /run/systemd/system ]] || die "systemd is required; container-only hosts are unsupported."
  export DEBIAN_FRONTEND=noninteractive
  info "Installing prerequisites..."
  apt-get update -qq || die "Failed to update apt"
  apt-get install -y -qq ca-certificates curl git openssl gnupg python3 util-linux >/dev/null || die "Failed to install prerequisites"
}

dns_check() {
  local domain="$1" public addresses
  info "Checking DNS A record against VPS public IPv4..."
  public="$(curl -4 -fsS --connect-timeout 6 --max-time 12 https://api.ipify.org)" || die "Cannot detect public IPv4."
  [[ "$public" =~ ^[0-9.]+$ ]] || die "Invalid public IPv4."
  addresses="$(timeout 15s getent ahostsv4 "$domain" | awk '$2 == "STREAM" {print $1}' | sort -u || true)"
  [[ -n "$addresses" ]] || die "DNS lookup failed or timed out (15s). Point $domain A record to $public, then retry."
  grep -Fxq "$public" <<< "$addresses" || die "DNS mismatch. Set $domain A record to $public and disable CDN proxying for installation."
  info "DNS IPv4 points to this VPS. Remove stale AAAA records if they point elsewhere."
}

install_docker() {
  if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
    info "Docker and Compose found."
  else
    info "Installing Docker Engine and Compose..."
    # shellcheck disable=SC1091
    . /etc/os-release
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL --retry 3 https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc || die "Docker signing key download failed."
    chmod a+r /etc/apt/keyrings/docker.asc
    printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu %s stable\n' \
      "$(dpkg --print-architecture)" "$(printf '%s' "$VERSION_CODENAME")" > /etc/apt/sources.list.d/docker.list
    apt-get update -qq || die "Docker apt repository unavailable."
    apt-get install -y -qq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin >/dev/null || die "Docker installation failed."
  fi
  systemctl enable --now docker >/dev/null || die "Cannot start Docker service."
  docker compose version >/dev/null || die "Docker Compose plugin unavailable."
}

check_ports() {
  if [[ ! -f "$ENV_FILE" ]] && command -v ss >/dev/null 2>&1; then
    if ss -H -ltn '( sport = :80 or sport = :443 )' | grep -q .; then
      die "Ports 80/443 are occupied. Stop the existing web server before installation."
    fi
  fi
}

preflight_existing() {
  [[ ! -L "$APP_DIR" ]] || die "$APP_DIR cannot be a symlink."
  if [[ ! -e "$APP_DIR" ]]; then info "New installation; no existing data to back up."; return; fi
  [[ -d "$APP_DIR/.git" && -f "$ENV_FILE" ]] || die "Existing installation is incomplete or not a StreamCore checkout; refusing overwrite."
  [[ "$(git -C "$APP_DIR" remote get-url origin || true)" == "$REPO_URL" ]] || die "Unexpected Git origin."
  [[ "$(git -C "$APP_DIR" branch --show-current)" == main ]] || die "Existing checkout must be on main."
  # Older installer chmod'ed this tracked script even though systemd invokes bash.
  # Normalize only the exact known mode-only change, never altered contents or staged edits.
  if [[ "$(git -C "$APP_DIR" diff --summary -- scripts/update-release.sh)" == " mode change 100644 => 100755 scripts/update-release.sh" ]] &&
     git -C "$APP_DIR" diff --cached --quiet -- scripts/update-release.sh &&
     [[ "$(git -C "$APP_DIR" hash-object scripts/update-release.sh)" == "$(git -C "$APP_DIR" rev-parse HEAD:scripts/update-release.sh)" ]]; then
    chmod 0644 "$APP_DIR/scripts/update-release.sh"
    info "Normalized legacy updater permission; file contents unchanged."
  fi
  [[ -z "$(git -C "$APP_DIR" status --porcelain --untracked-files=no)" ]] || die "Local tracked changes detected; refusing overwrite."
  local container desired stamp stage_file
  container="$(cd "$APP_DIR" && docker compose ps -q dashboard)" || die "Cannot inspect existing dashboard."
  [[ -n "$container" ]] || die "Start the existing dashboard before upgrade so its database can be backed up."
  local config_files
  config_files="$(docker inspect --format '{{ index .Config.Labels "com.docker.compose.project.config_files" }}' "$container")" || die "Cannot inspect existing Compose configuration."
  if [[ "$config_files" == *compose.ingest.yaml* && "${COMPOSE_FILE:-}" != *compose.ingest.yaml* ]] && ! grep -Eq '^COMPOSE_FILE=.*compose.ingest.yaml([:[:space:]]|$)' "$ENV_FILE"; then
    die "Existing OBS ingest overlay detected. Re-run with COMPOSE_FILE=compose.yaml:compose.ingest.yaml to preserve it."
  fi
  desired="$(cd "$APP_DIR" && docker compose exec -T dashboard python3 -c 'import sqlite3; db=sqlite3.connect("/data/streamcore.sqlite3"); print(db.execute("SELECT count(*) FROM channels WHERE desired=1").fetchone()[0])')" || die "Unable to determine active streams; upgrade stopped."
  [[ "$desired" == 0 ]] || die "Stop all active channels and cancel imminent schedules before upgrading."
  # Reject imminent scheduled starts as well as running channels.
  (cd "$APP_DIR" && docker compose exec -T dashboard python3 -c '
import sqlite3,time
with sqlite3.connect("/data/streamcore.sqlite3") as db:
    if db.execute("SELECT 1 FROM sqlite_master WHERE type=? AND name=?",("table","channel_schedules")).fetchone():
        if db.execute("SELECT 1 FROM channel_schedules WHERE status=? AND start_at<=? LIMIT 1",("pending",int(time.time())+1800)).fetchone():
            raise SystemExit(1)
') || die "A schedule is due within 30 minutes or cannot be checked; cancel it before upgrade."
  stamp="$(date -u +%Y%m%dT%H%M%SZ)-$$"
  BACKUP_DIR="$BACKUP_ROOT/$stamp"
  install -d -m 0700 "$BACKUP_DIR"
  cp -p "$ENV_FILE" "$BACKUP_DIR/dot-env"
  git -C "$APP_DIR" rev-parse HEAD > "$BACKUP_DIR/previous-commit"
  stage_file="/tmp/streamcore-install-$stamp.sqlite3"
  (cd "$APP_DIR" && docker compose exec -T dashboard python3 - "$stage_file" <<'PYBACKUP'
import sqlite3,sys
with sqlite3.connect("/data/streamcore.sqlite3") as src, sqlite3.connect(sys.argv[1]) as dst:
    src.backup(dst)
    if dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
        raise RuntimeError("Backup integrity check failed")
PYBACKUP
  ) || die "SQLite backup failed; upgrade stopped."
  docker cp "$container:$stage_file" "$BACKUP_DIR/database.sqlite3" || die "Could not export database snapshot."
  (cd "$APP_DIR" && docker compose exec -T dashboard rm -f -- "$stage_file") || die "Could not remove temporary backup."
  chmod 600 "$BACKUP_DIR/"*
  info "Private database + configuration backup: $BACKUP_DIR"
  info "Uploaded media and Docker volumes will not be deleted."
}

get_project() {
  [[ ! -L "$APP_DIR" ]] || die "$APP_DIR cannot be a symlink."
  local target stage_dir
  if [[ -d "$APP_DIR/.git" ]]; then
    info "Fetching StreamCore main (fast-forward only)…"
    if [[ "$(git -C "$APP_DIR" rev-parse --is-shallow-repository)" == true ]]; then
      git -C "$APP_DIR" fetch --quiet --unshallow origin main || die "Could not fetch full main history."
    else
      git -C "$APP_DIR" fetch --quiet origin main || die "Could not fetch main."
    fi
    target="${INSTALL_REF:-origin/main}"
    git -C "$APP_DIR" merge-base --is-ancestor "$target" origin/main || die "Requested revision is not in repository main."
    git -C "$APP_DIR" merge-base --is-ancestor HEAD "$target" || die "Refusing downgrade or unrelated history."
    git -C "$APP_DIR" merge --ff-only --quiet "$target" || die "Fast-forward update failed."
  elif [[ -e "$APP_DIR" ]]; then
    die "$APP_DIR already exists and is not a StreamCore checkout."
  else
    info "Downloading StreamCore…"
    stage_dir="$(mktemp -d "${APP_DIR}.download.XXXXXXXX")"
    if ! git clone --quiet --branch main "$REPO_URL" "$stage_dir"; then
      rmdir "$stage_dir" 2>/dev/null || true
      die "Could not clone repository."
    fi
    if [[ -n "$INSTALL_REF" ]]; then
      if ! git -C "$stage_dir" merge-base --is-ancestor "$INSTALL_REF" origin/main ||
         ! git -C "$stage_dir" checkout --quiet -B main "$INSTALL_REF"; then
        die "Requested revision could not be verified in main. Temporary checkout: $stage_dir"
      fi
    fi
    mv -T -- "$stage_dir" "$APP_DIR" || die "Could not install checkout."
  fi
  mkdir -p "$APP_DIR/media"
  info "Revision: $(git -C "$APP_DIR" rev-parse --short HEAD)  |  Version: $(cat "$APP_DIR/VERSION")"
}

configure() {
  local domain="$1" username password secret tmp old_domain
  username="$(env_value ADMIN_USERNAME)"
  password="$(env_value ADMIN_PASSWORD)"
  secret="$(env_value SESSION_SECRET)"
  if [[ -f "$ENV_FILE" ]]; then
    EXISTING_CONFIG=1
    [[ $(printf '%s' "$password" | wc -c) -ge 12 && $(printf '%s' "$secret" | wc -c) -ge 32 ]] ||
      die "Existing .env credentials invalid; refusing to overwrite encrypted destination keys."
    [[ -n "$username" ]] || username="admin"
    old_domain="$(env_value STREAM_DOMAIN)"
    if [[ "$domain" != "$old_domain" ]]; then
      tmp="$(mktemp "$APP_DIR/.env.XXXXXXXX")"
      # Only the hostname changes. Preserve custom encoder and auto-update settings.
      awk -v value="$domain" 'BEGIN{seen=0}
        /^STREAM_DOMAIN=/ {print "STREAM_DOMAIN="value;seen=1;next}
        {print}
        END{if(!seen)print "STREAM_DOMAIN="value}' "$ENV_FILE" > "$tmp"
      chmod 600 "$tmp"
      mv -f "$tmp" "$ENV_FILE"
    fi
    info "Preserving existing credentials, stream encryption and custom .env settings."
  else
    username="admin_$(openssl rand -hex 3)"
    password="$(openssl rand -hex 20)"
    secret="$(openssl rand -hex 32)"
    tmp="$(mktemp "$APP_DIR/.env.XXXXXXXX")"
    {
      printf 'STREAM_DOMAIN=%s\n' "$domain"
      printf 'ADMIN_USERNAME=%s\n' "$username"
      printf 'ADMIN_PASSWORD=%s\n' "$password"
      printf 'SESSION_SECRET=%s\n' "$secret"
      printf 'COOKIE_SECURE=true\nMAX_UPLOAD_MB=1024\n'
      printf 'AUTO_UPDATE_ENABLED=true\nAUTO_UPDATE_CHANNEL=%s\nAUTO_UPDATE_ALLOW_LIVE=false\n' "${INSTALL_UPDATE_CHANNEL:-stable}"
    } > "$tmp"
    chmod 600 "$tmp"
    mv -f "$tmp" "$ENV_FILE"
  fi
  if [[ -n "${INSTALL_UPDATE_CHANNEL:-}" && "${EXISTING_CONFIG:-0}" == 1 ]]; then
    tmp="$(mktemp "$APP_DIR/.env.XXXXXXXX")"
    awk -v value="$INSTALL_UPDATE_CHANNEL" 'BEGIN{seen=0}
      /^AUTO_UPDATE_CHANNEL=/ {if(!seen)print "AUTO_UPDATE_CHANNEL="value;seen=1;next}
      {print}
      END{if(!seen)print "AUTO_UPDATE_CHANNEL="value}' "$ENV_FILE" > "$tmp"
    chmod 600 "$tmp"
    mv -f "$tmp" "$ENV_FILE"
  fi
  if [[ -n "${INSTALL_UPDATE_CHANNEL:-}" ]]; then info "Selected update channel: $INSTALL_UPDATE_CHANNEL"; fi
  LOGIN_USERNAME="$username"
  LOGIN_PASSWORD="$password"
}

start_stack() {
  if command -v ufw >/dev/null 2>&1 && ufw status | grep -q '^Status: active'; then
    info "Allowing HTTPS/HTTP through existing UFW..."
    ufw allow 80/tcp >/dev/null
    ufw allow 443/tcp >/dev/null
    ufw allow 443/udp >/dev/null
  fi
  info "Validating Compose, building the dashboard and starting services..."
  (cd "$APP_DIR" && docker compose config --quiet) || die "Invalid Docker Compose configuration."
  (cd "$APP_DIR" && docker compose up -d --build) || die "Containers failed to start. Inspect docker compose ps."
}

check_https() {
  local domain="$1" attempt reply
  info "Waiting for Caddy to issue a trusted SSL certificate..."
  for ((attempt=1;attempt<=24;attempt++)); do
    if (( attempt==1 || attempt%4==0 )); then info "TLS readiness check $attempt/24"; fi
    reply="$(curl --noproxy '*' -fsS --max-time 8 "https://$domain/health" 2>/dev/null)" || reply=""
    if [[ "$reply" == *'"ok":true'* ]]; then
      local running service
      running="$(cd "$APP_DIR" && docker compose ps --status running --services)" || die "Could not inspect service health."
      for service in dashboard mediamtx caddy; do
        grep -Fxq "$service" <<< "$running" || die "Required service $service is not running."
      done
      info "Trusted HTTPS, application health and three services confirmed."
      return 0
    fi
    sleep 5
  done
  die "HTTPS validation failed. Verify DNS (including AAAA), provider firewall and ports 80/443. Inspect: cd /opt/streamcore && docker compose logs caddy"
}

main() {
  parse_domain_arg "$@"
  if (( INSTALL_PREVIEW )); then preview_install; return; fi
  banner
  trap 'printf "\n[ERROR] Stage %s/%s: %s (exit %s)\n" "$UI_STAGE" "$UI_TOTAL" "$UI_LABEL" "$?" >&2' ERR
  local domain old
  EXISTING_CONFIG=0; BACKUP_DIR=""
  stage "System prerequisites"
  prerequisites
  exec 9>/run/lock/streamcore-update.lock
  flock -n 9 || die "Another StreamCore install/update is running; retry later."
  stage_done
  stage "Domain & network"
  old="$(env_value STREAM_DOMAIN)"
  if [[ -n "$DOMAIN_CLI" ]]; then
    domain="$DOMAIN_CLI"
    info "Using domain: $domain"
  else
    get_domain "$old"
    domain="$DOMAIN_INPUT"
  fi
  dns_check "$domain"
  check_ports
  stage_done
  stage "Docker engine"
  install_docker
  stage_done
  stage "Existing installation safety"
  preflight_existing
  stage_done
  stage "Verified source"
  get_project
  stage_done
  stage "Private configuration"
  configure "$domain"
  stage_done
  stage "Build & launch"
  start_stack
  stage_done
  stage "HTTPS & health"
  check_https "$domain"
  info "Setting up release-update timer (active streams defer updates by default)."
  bash "$APP_DIR/scripts/install-updater.sh" || die "Could not install the release-update timer."
  stage_done
  printf '\n%s\n' "$(paint '1;32' '╭────────────────────────────────────────────╮')"
  printf '%s\n' "$(paint '1;32' '│  [8/8] [========] STREAMCORE READY          │')"
  printf '%s\n' "$(paint '1;32' '╰────────────────────────────────────────────╯')"
  printf '  Panel     https://%s\n' "$domain"
  printf '  Username  %s\n' "$LOGIN_USERNAME"
  if (( EXISTING_CONFIG )); then printf '  Password  unchanged (private .env)\n'; else printf '  Password  %s\n' "$LOGIN_PASSWORD"; fi
  printf '  HLS       https://%s/live/main/index.m3u8\n' "$domain"
  printf '  Location  %s\n' "$APP_DIR"
  if [[ -n "$BACKUP_DIR" ]]; then printf '  Backup    %s\n' "$BACKUP_DIR"; fi
  printf '  Next      Log in and press Start on the main channel.\n'
  printf '  Keep your credentials private. Alpha: verify actual stream playback.\n\n'
  (cd "$APP_DIR" && docker compose ps)
}

if [[ "${STREAMCORE_SOURCE_ONLY:-0}" != "1" ]]; then
  main "$@"
fi
