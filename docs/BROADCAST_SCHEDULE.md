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
- Recurrence and timed scene transitions are separate future milestones.
