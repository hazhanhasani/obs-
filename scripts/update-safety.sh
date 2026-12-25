#!/usr/bin/env bash
# Source from the updater after defining setting() and say().
can_update_now(){
  [[ "$(setting AUTO_UPDATE_ALLOW_LIVE)" != "true" ]] || return 0
  local desired
  desired="$(docker compose exec -T dashboard python3 -c '
import sqlite3
with sqlite3.connect("/data/streamcore.sqlite3") as db:
 print(db.execute("SELECT count(*) FROM channels WHERE desired=1").fetchone()[0])
' 2>/dev/null)" || { say "Cannot determine live stream state: postponed."; return 1; }
  [[ "$desired" =~ ^[0-9]+$ ]] || { say "Invalid active channel count; deferring update."; return 1; }
  if (( desired > 0 )); then say "Live channels active; deferring update."; return 1; fi
  if ! docker compose exec -T dashboard python3 -c '
import sqlite3,time
with sqlite3.connect("/data/streamcore.sqlite3") as db:
    if db.execute("SELECT 1 FROM sqlite_master WHERE type=? AND name=?",("table","channel_schedules")).fetchone():
        if db.execute("SELECT 1 FROM channel_schedules WHERE status=? AND start_at<=? LIMIT 1",("pending",int(time.time())+1800)).fetchone():
            raise SystemExit(1)
' >/dev/null 2>&1; then
    say "Imminent schedule or unavailable schedule state; deferring update."
    return 1
  fi
  return 0
}
