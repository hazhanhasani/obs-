"""One persistent UTC playback window per channel, driven by existing supervisor."""
from datetime import datetime, timedelta
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_ADVANCE = 365 * 86400
MAX_DURATION = 30 * 86400
WEEKLY_GRACE = 30
MAX_WEEKLY_MINUTES = 720


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS channel_schedules (
        channel TEXT PRIMARY KEY, start_at INTEGER NOT NULL,
        end_at INTEGER NOT NULL, status TEXT NOT NULL)""")
    columns = {row[1] for row in db.execute("PRAGMA table_info(channel_schedules)")}
    for name, kind in (("weekly_days", "INTEGER"), ("weekly_time", "TEXT"),
                       ("weekly_zone", "TEXT"), ("weekly_minutes", "INTEGER")):
        if name not in columns:
            db.execute(f"ALTER TABLE channel_schedules ADD COLUMN {name} {kind}")


def get(db, channel):
    row = db.execute("SELECT start_at,end_at,status,weekly_days,weekly_time,weekly_zone,weekly_minutes FROM channel_schedules WHERE channel=?", (channel,)).fetchone()
    if row is None:
        return None
    start, end, status, mask, wall, zone, minutes = row
    result = {"start_at":start, "end_at":end, "status":status}
    if mask is not None:
        result["weekly"] = {"weekdays":days_from_mask(mask), "local_time":wall, "timezone":zone, "duration_minutes":minutes}
    return result


def days_from_mask(mask):
    return [day for day in range(7) if mask & (1 << day)]


def next_weekly(after, weekdays, wall, zone):
    if (not isinstance(weekdays, (list, tuple)) or not 1 <= len(weekdays) <= 7
            or any(type(day) is not int or not 0 <= day <= 6 for day in weekdays)
            or len(set(weekdays)) != len(weekdays)):
        raise ValueError("حداقل یک روز معتبر و غیرتکراری انتخاب کنید.")
    if not isinstance(wall, str) or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", wall):
        raise ValueError("ساعت محلی معتبر نیست.")
    if (not isinstance(zone, str) or len(zone)>100 or ".." in zone
            or zone in {"localtime","posixrules","Factory"} or zone.startswith(("posix/","right/"))
            or not re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*", zone)):
        raise ValueError("منطقهٔ زمانی IANA معتبر نیست.")
    try:
        tz = ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("منطقهٔ زمانی IANA یافت نشد.") from None
    day = datetime.fromtimestamp(after, tz).date()
    hour, minute = map(int, wall.split(":"))
    for offset in range(15):
        candidate = day + timedelta(days=offset)
        if candidate.weekday() not in weekdays:
            continue
        naive = datetime(candidate.year,candidate.month,candidate.day,hour,minute)
        stamps = set()
        for fold in (0, 1):
            stamp = int(naive.replace(tzinfo=tz, fold=fold).timestamp())
            if datetime.fromtimestamp(stamp, tz).replace(tzinfo=None)==naive:
                stamps.add(stamp)
        # Nonexistent local times are skipped. Repeated hour runs only once.
        if stamps and min(stamps)>after:
            return min(stamps)
    raise ValueError("بازهٔ هفتگی بعدی پیدا نشد.")


def save(db, channel, start, end, now):
    if not now < start < end or start-now > MAX_ADVANCE or end-start > MAX_DURATION:
        raise ValueError("زمان آغاز باید در آینده و پایان پس از آغاز باشد؛ حداکثر مدت ۳۰ روز است.")
    db.execute("""INSERT INTO channel_schedules(channel,start_at,end_at,status)
        VALUES(?,?,?,'pending') ON CONFLICT(channel) DO UPDATE SET
        start_at=excluded.start_at,end_at=excluded.end_at,status='pending',
        weekly_days=NULL,weekly_time=NULL,weekly_zone=NULL,weekly_minutes=NULL""", (channel,start,end))


def save_weekly(db, channel, weekdays, wall, zone, minutes, now):
    if type(minutes) is not int or not 1 <= minutes <= MAX_WEEKLY_MINUTES:
        raise ValueError("مدت پخش باید بین ۱ تا ۷۲۰ دقیقه باشد.")
    start = next_weekly(now, weekdays, wall, zone)
    mask = sum(1 << day for day in weekdays)
    db.execute("""INSERT INTO channel_schedules(channel,start_at,end_at,status,weekly_days,weekly_time,weekly_zone,weekly_minutes)
        VALUES(?,?,?,'pending',?,?,?,?) ON CONFLICT(channel) DO UPDATE SET
        start_at=excluded.start_at,end_at=excluded.end_at,status='pending',
        weekly_days=excluded.weekly_days,weekly_time=excluded.weekly_time,
        weekly_zone=excluded.weekly_zone,weekly_minutes=excluded.weekly_minutes""",
        (channel,start,start+minutes*60,mask,wall,zone,minutes))


def cancel(db, channel):
    db.execute("UPDATE channel_schedules SET status='cancelled' WHERE channel=? AND status IN ('pending','active')", (channel,))


def remove(db, channel):
    db.execute("DELETE FROM channel_schedules WHERE channel=?", (channel,))


def tick(db, now):
    # The caller already holds the same controller lock as manual operations.
    # No extra polling thread, writes only when a transition is due.
    rows = db.execute("""SELECT channel,start_at,end_at,status,weekly_days,weekly_time,weekly_zone,weekly_minutes FROM channel_schedules
        WHERE (status='pending' AND start_at<=?) OR (status='active' AND end_at<=?)""", (now, now)).fetchall()
    events=[]
    for channel, start, end, status, mask, wall, zone, minutes in rows:
        if mask is not None and (status=="active" or now>=end or now-start>WEEKLY_GRACE):
            events.append("schedule.stop" if status=="active" else "schedule.missed")
            if status=="active":
                db.execute("UPDATE channels SET desired=0 WHERE id=?", (channel,))
            try:
                next_start=next_weekly(now,days_from_mask(mask),wall,zone)
            except ValueError:
                # A changed or unavailable timezone database must never poison the supervisor.
                db.execute("UPDATE channel_schedules SET status='cancelled' WHERE channel=?", (channel,))
                events.append("schedule.invalid")
            else:
                db.execute("UPDATE channel_schedules SET start_at=?,end_at=?,status='pending' WHERE channel=?",
                           (next_start,next_start+minutes*60,channel))
        elif status == "pending" and now >= end:
            events.append("schedule.missed")
            db.execute("UPDATE channel_schedules SET status='missed' WHERE channel=?", (channel,))
        elif status == "pending":
            events.append("schedule.start")
            db.execute("UPDATE channels SET desired=1 WHERE id=?", (channel,))
            db.execute("UPDATE channel_schedules SET status='active' WHERE channel=?", (channel,))
        else:
            events.append("schedule.stop")
            db.execute("UPDATE channels SET desired=0 WHERE id=?", (channel,))
            db.execute("UPDATE channel_schedules SET status='completed' WHERE channel=?", (channel,))
    return events
