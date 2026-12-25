#!/usr/bin/env bash
set -Eeuo pipefail
source "$(dirname "$0")/../scripts/update-safety.sh"
live=false
fixture_desired=0
near=0
queries=0
setting(){ printf '%s\n' "$live"; }
say(){ :; }
docker(){
  case "$*" in
    *"SELECT count(*) FROM channels"*) printf '%s\n' "$fixture_desired";;
    *"channel_schedules"*) return "$near";;
    *) return 1;;
  esac
}
can_update_now
fixture_desired=1
if can_update_now; then echo "Active broadcast not deferred"; exit 1; fi
fixture_desired=0;near=1
if can_update_now; then echo "Imminent schedule not deferred"; exit 1; fi
near=0;fixture_desired=invalid
if can_update_now; then echo "Invalid state not deferred"; exit 1; fi
live=true
can_update_now
echo "Update active/imminent/unknown state guard: PASS"
