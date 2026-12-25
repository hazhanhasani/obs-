# Broadcast scheduling
Use **زمان‌بندی پخش** on a stopped channel. Enter start and end in the browser's
local time. They are converted to Unix UTC seconds and saved in SQLite. One
one-shot window per channel, up to 30 days long and starting within one year.
The saved source (test, single file, playlist or scene) is checked when
scheduling; existing destinations remain as configured. The existing supervisor
starts and stops the publisher, including intervals spanning midnight. There is
no second worker, timer service, or video encoder. The actual publisher state
remains independent from the planned time-window state.

- Changes to ordinary file/playlist/test sources cancel the window when saved.
  Scene edits use the saved scene at the start; live scene changes keep the end
  time, avoiding an indefinitely running scheduled publisher.
- Manual Start/Stop supersedes the pending or active schedule. Cancel a pending
  window without starting the channel; cancel an active window to stop it.
- Restart during a window resumes the desired publisher; if the full window was
  missed, do not start a late broadcast. A completed window is never replayed
  even if the clock moves backwards.
- The supervisor evaluates due windows on its normal three-second tick, not to
  the millisecond. Encoder startup, network problems and recovery may affect
  actual broadcast availability; a completed window does not guarantee
  successful delivery. Server clock synchronization is required.
- Local datetime inputs reject nonexistent daylight-saving wall times; the
  browser's normal interpretation applies to repeated wall times. The schedule
  is stored as UTC and unaffected by later timezone changes.
- Timed scene transitions remain a separate future milestone.

## Weekly recurrence
Choose **هفتگی**, one or more weekdays, a local start time, an IANA timezone
(e.g. Asia/Tehran) and a fixed elapsed duration of 1–720 minutes. The browser
suggests its timezone, but the selected zone is stored and used by the server.
The next/current occurrence is displayed in that zone. Only one schedule
(one-shot or weekly) exists per channel; a new save replaces it.

- The next occurrence is computed using the server's IANA timezone database
  (included in the dashboard image). Missing spring-forward wall times are
  skipped; ambiguous fall-back ones use the earlier instant only. Duration
  is elapsed seconds, even across a clock change or midnight.
- A pending occurrence starts within a 30-second grace window; a missed
  occurrence advances directly to the next future start, not a backlog.
  Already active playback resumes after restart until its original end.
- End transitions stop the existing publisher and store the next occurrence.
  Manual Start/Stop, source replacement, cancellation and deletion retain
  their existing behavior and cancel the recurrence; no background schedule
  runs after cancellation. Cancel during active playback stops it.
- Schedule state is not proof of actual successful media delivery. A live
  ingest source still needs its authorized connected publisher.
- The supervisor uses its existing tick; no extra worker or encoder, and no
  recurring database write between transitions. Timezones use the installed
  tzdata rules; replacement rules apply to newly computed windows.
- `PUT /api/channels/{channel}/schedule/weekly` accepts
  `{"weekdays":[0,2],"local_time":"09:30","timezone":"Asia/Tehran","duration_minutes":45}`
  (Monday=0, Sunday=6). Same authenticated/CSRF checks and stopped-channel
  requirement as one-shot scheduling. Existing API and SQLite rows remain
  compatible through nullable additive columns.
- Tests use deterministic UTC clocks for Tehran, DST gap/fold, missed
  occurrence, legacy migration, cancellation and replacement; real mobile
  browser tests verify both one-time and weekly scheduling UI.
