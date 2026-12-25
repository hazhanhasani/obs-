#!/usr/bin/env bash
set -Eeuo pipefail
export STREAMCORE_SOURCE_ONLY=1
# shellcheck source=../install.sh
source "$(dirname "$0")/../install.sh"
for name in stream.example.com live-23.example.org a.b; do
  valid_domain "$name" || { echo "Expected valid domain: $name"; exit 1; }
done
for name in '' localhost a.local a.test a.invalid a.example https://example.com example.com/path example..com -example.com example-.com example.com:443; do
  if valid_domain "$name"; then echo "Expected invalid domain: $name"; exit 1; fi
done
parse_domain_arg --domain OBS.BluePanel.ir
[[ "$DOMAIN_CLI" == "obs.bluepanel.ir" ]] || { echo "Long --domain flag failed"; exit 1; }
parse_domain_arg -d live.example.net
[[ "$DOMAIN_CLI" == "live.example.net" ]] || { echo "Short -d flag failed"; exit 1; }
parse_domain_arg
[[ -z "$DOMAIN_CLI" ]] || { echo "Interactive default failed"; exit 1; }
if (parse_domain_arg --domain "https://example.com") >/dev/null 2>&1; then
  echo "Invalid URL incorrectly accepted"; exit 1
fi
echo "Installer domain and CLI tests: PASS"

# Existing .env must preserve arbitrary extra settings and encryption secrets.
test_dir="$(mktemp -d)"
APP_DIR="$test_dir"
ENV_FILE="$test_dir/.env"
printf '%s\n' \
  'STREAM_DOMAIN=old.example.org' 'ADMIN_USERNAME=testadmin' \
  'ADMIN_PASSWORD=abcdefghijklmnopqrstuvwx' \
  'SESSION_SECRET=1234567890123456789012345678901234567890' \
  'SCENE_ENCODER_PRESET=superfast' 'AUTO_UPDATE_ALLOW_LIVE=true' > "$ENV_FILE"
configure "new.example.org"
grep -qx 'STREAM_DOMAIN=new.example.org' "$ENV_FILE"
grep -qx 'SCENE_ENCODER_PRESET=superfast' "$ENV_FILE"
grep -qx 'AUTO_UPDATE_ALLOW_LIVE=true' "$ENV_FILE"
grep -qx 'SESSION_SECRET=1234567890123456789012345678901234567890' "$ENV_FILE"
rm -- "$ENV_FILE"
rmdir -- "$test_dir"
echo "Existing configuration preservation: PASS"

# Preview is a true no-op; cannot display a successful deployment or invent credentials.
preview="$(STREAMCORE_SOURCE_ONLY=0 NO_COLOR=1 bash "$(dirname "$0")/../install.sh" --preview)"
[[ "$(grep -c '^\[[1-8]/8\]' <<< "$preview")" == 8 ]]
grep -q 'PREVIEW COMPLETE' <<< "$preview"
! grep -q 'STREAMCORE READY' <<< "$preview"
! grep -q $'\033' <<< "$preview"
parse_domain_arg --ref "$(printf 'a%.0s' {1..40})" --domain stream.example.com
[[ "$INSTALL_REF" == "$(printf 'a%.0s' {1..40})" && "$DOMAIN_CLI" == stream.example.com ]]
if (parse_domain_arg --ref main) >/dev/null 2>&1; then
  echo "Mutable ref incorrectly accepted"; exit 1
fi
echo "Installer UI and immutable ref validation: PASS"

# Use a self-contained fake repository, never a VPS, for pinned/fast-forward checks.
repo_dir="$(mktemp -d)"
trap 'rm -rf -- "$repo_dir"' EXIT
git init -q -b main "$repo_dir/origin"
git -C "$repo_dir/origin" config user.email test@example.invalid
git -C "$repo_dir/origin" config user.name test
echo 0.1.0-alpha > "$repo_dir/origin/VERSION"
git -C "$repo_dir/origin" add VERSION
git -C "$repo_dir/origin" commit -qm first
first="$(git -C "$repo_dir/origin" rev-parse HEAD)"
echo 0.2.0-alpha > "$repo_dir/origin/VERSION"
git -C "$repo_dir/origin" commit -qam second
second="$(git -C "$repo_dir/origin" rev-parse HEAD)"
APP_DIR="$repo_dir/install"
REPO_URL="$repo_dir/origin"
INSTALL_REF="$first"
get_project
[[ "$(git -C "$APP_DIR" rev-parse HEAD)" == "$first" ]]
[[ "$(git -C "$APP_DIR" branch --show-current)" == main ]]
INSTALL_REF="$second"
get_project
[[ "$(git -C "$APP_DIR" rev-parse HEAD)" == "$second" ]]
INSTALL_REF="$first"
if (get_project) >/dev/null 2>&1; then
  echo "Downgrade incorrectly accepted"; exit 1
fi
[[ "$(git -C "$APP_DIR" rev-parse HEAD)" == "$second" ]]
echo "Pinned install, upgrade and downgrade protection: PASS"

# Isolated simulated Compose calls exercise guards and backup wiring.
ENV_FILE="$APP_DIR/.env"
BACKUP_ROOT="$repo_dir/backups"
printf '%s\n' 'STREAM_DOMAIN=stream.example.com' 'ADMIN_USERNAME=testadmin' 'ADMIN_PASSWORD=test-password-only' 'SESSION_SECRET=test-secret-only-not-for-production' > "$ENV_FILE"
active=1
imminent=0
overlay=0
docker() {
  case "$1 $2" in
    "compose ps") printf 'fixture-container\n';;
    "inspect --format")
      if (( overlay )); then printf '%s/compose.yaml,%s/compose.ingest.yaml\n' "$APP_DIR" "$APP_DIR"; else printf '%s/compose.yaml\n' "$APP_DIR"; fi;;
    "compose exec")
      if [[ "$*" == *"SELECT count(*) FROM channels"* ]]; then printf '%s\n' "$active"
      elif [[ "$*" == *"channel_schedules"* ]]; then return "$imminent"
      elif [[ "$*" == *"python3 - "* ]]; then
        # The real script is fed to Python on stdin; substitute fixture DB path.
        local script
        script="$(cat)"
        script="${script//\/data\/streamcore.sqlite3/$repo_dir\/source.sqlite3}"
        # Staged path is under /tmp, safe and private in this fixture.
        python3 -c "$script" "${@: -1}"
      elif [[ "$*" == *" rm -f -- "* ]]; then rm -f -- "${@: -1}"
      else return 1; fi;;
    "cp fixture-container:"*) cp -- "${2#fixture-container:}" "$3";;
    *) printf 'Unexpected isolated docker call\n' >&2; return 1;;
  esac
}
if (preflight_existing) >/dev/null 2>&1; then echo "Active broadcast not blocked"; exit 1; fi
active=0; imminent=1
if (preflight_existing) >/dev/null 2>&1; then echo "Imminent schedule not blocked"; exit 1; fi
imminent=0; overlay=1
if (preflight_existing) >/dev/null 2>&1; then echo "Existing optional overlay not protected"; exit 1; fi
overlay=0
python3 - "$repo_dir/source.sqlite3" <<'PY'
import sqlite3,sys
with sqlite3.connect(sys.argv[1]) as db:
    db.execute("CREATE TABLE sample (value TEXT)")
    db.execute("INSERT INTO sample VALUES ('fixture only')")
PY
preflight_existing
[[ -f "$BACKUP_DIR/database.sqlite3" && -f "$BACKUP_DIR/dot-env" ]]
[[ "$(stat -c '%a' "$BACKUP_DIR")" == 700 ]]
[[ "$(stat -c '%a' "$BACKUP_DIR/dot-env")" == 600 ]]
python3 - "$BACKUP_DIR/database.sqlite3" <<'PY'
import sqlite3,sys
with sqlite3.connect(sys.argv[1]) as db:
    assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
    assert db.execute("SELECT value FROM sample").fetchone()[0]=="fixture only"
PY
echo "Upgrade safeguards and isolated SQLite backup: PASS"
parse_domain_arg --updates alpha
[[ "$INSTALL_UPDATE_CHANNEL" == alpha ]]
if (parse_domain_arg --updates beta) >/dev/null 2>&1; then
  echo "Unsupported update channel accepted"; exit 1
fi
# Already-established fixture env, change only explicitly-selected channel.
configure stream.example.com
grep -qx 'AUTO_UPDATE_CHANNEL=alpha' "$ENV_FILE"
grep -qx 'ADMIN_PASSWORD=test-password-only' "$ENV_FILE"
parse_domain_arg
configure stream.example.com
grep -qx 'AUTO_UPDATE_CHANNEL=alpha' "$ENV_FILE"
echo "Explicit alpha channel and existing credentials preservation: PASS"
