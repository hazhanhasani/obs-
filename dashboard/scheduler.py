"""One persistent UTC playback window per channel, driven by existing supervisor."""
MAX_ADVANCE = 365 * 86400
MAX_DURATION = 30 * 86400


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS channel_schedules (
        channel TEXT PRIMARY KEY, start_at INTEGER NOT NULL,
        end_at INTEGER NOT NULL, status TEXT NOT NULL)""")


def get(db, channel):
    row = db.execute("SELECT start_at,end_at,status FROM channel_schedules WHERE channel=?", (channel,)).fetchone()
    return dict(row) if row is not None else None


def save(db, channel, start, end, now):
    if not now < start < end or start-now > MAX_ADVANCE or end-start > MAX_DURATION:
        raise ValueError("زمان آغاز باید در آینده و پایان پس از آغاز باشد؛ حداکثر مدت ۳۰ روز است.")
    db.execute("""INSERT INTO channel_schedules(channel,start_at,end_at,status)
        VALUES(?,?,?,'pending') ON CONFLICT(channel) DO UPDATE SET
        start_at=excluded.start_at,end_at=excluded.end_at,status='pending'""", (channel,start,end))


def cancel(db, channel):
    db.execute("UPDATE channel_schedules SET status='cancelled' WHERE channel=? AND status IN ('pending','active')", (channel,))


def remove(db, channel):
    db.execute("DELETE FROM channel_schedules WHERE channel=?", (channel,))


def tick(db, now):
    # The caller already holds the same controller lock as manual operations.
    # No extra polling thread, writes only when a transition is due.
    rows = db.execute("""SELECT channel,start_at,end_at,status FROM channel_schedules
        WHERE (status='pending' AND start_at<=?) OR (status='active' AND end_at<=?)""", (now, now)).fetchall()
    for channel, start, end, status in rows:
        if status == "pending" and now >= end:
            db.execute("UPDATE channel_schedules SET status='missed' WHERE channel=?", (channel,))
        elif status == "pending":
            db.execute("UPDATE channels SET desired=1 WHERE id=?", (channel,))
            db.execute("UPDATE channel_schedules SET status='active' WHERE channel=?", (channel,))
        else:
            db.execute("UPDATE channels SET desired=0 WHERE id=?", (channel,))
            db.execute("UPDATE channel_schedules SET status='completed' WHERE channel=?", (channel,))
