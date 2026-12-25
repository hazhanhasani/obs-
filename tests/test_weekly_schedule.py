"""Weekly schedules: real timezone math and persistent transitions."""
import sqlite3
from datetime import datetime, timezone
import pytest
import scheduler

def utc(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=timezone.utc).timestamp())

def test_legacy_migration_and_weekly_transitions():
    db=sqlite3.connect(":memory:")
    db.row_factory=sqlite3.Row
    db.execute("CREATE TABLE channels(id TEXT PRIMARY KEY, desired INT)")
    db.execute("INSERT INTO channels VALUES('test',0)")
    db.execute("CREATE TABLE channel_schedules(channel TEXT PRIMARY KEY,start_at INTEGER NOT NULL,end_at INTEGER NOT NULL,status TEXT NOT NULL)")
    db.execute("INSERT INTO channel_schedules VALUES('test',1,2,'completed')")
    scheduler.init(db); scheduler.init(db)
    assert scheduler.get(db,"test")=={"start_at":1,"end_at":2,"status":"completed"}
    now=utc("2027-01-03T00:00:00")
    scheduler.save_weekly(db,"test",[0,2],"09:00","Asia/Tehran",30,now)
    start=utc("2027-01-04T05:30:00")
    assert scheduler.get(db,"test")["start_at"]==start
    assert scheduler.tick(db,start-1)==[]
    assert db.execute("SELECT desired FROM channels").fetchone()[0]==0
    assert scheduler.tick(db,start)==["schedule.start"]
    assert scheduler.tick(db,start+2)==[]
    assert db.execute("SELECT desired FROM channels").fetchone()[0]==1
    assert scheduler.tick(db,start+1800)==["schedule.stop"]
    assert db.execute("SELECT desired FROM channels").fetchone()[0]==0
    next_start=utc("2027-01-06T05:30:00")
    assert scheduler.get(db,"test")["start_at"]==next_start
    assert scheduler.tick(db,next_start+31)==["schedule.missed"]
    assert db.execute("SELECT desired FROM channels").fetchone()[0]==0
    assert scheduler.get(db,"test")["start_at"]==utc("2027-01-11T05:30:00")
    scheduler.cancel(db,"test")
    assert scheduler.tick(db,utc("2027-01-11T05:30:00"))==[]
    assert db.execute("SELECT desired FROM channels").fetchone()[0]==0
    scheduler.save(db,"test",now+100,now+200,now)
    assert "weekly" not in scheduler.get(db,"test")

def test_dst_gap_fold_and_fixed_elapsed_duration():
    # Sunday spring-forward 02:30 never exists, so skip that occurrence.
    s=scheduler.next_weekly(utc("2027-03-13T00:00:00"),[6],"02:30","America/New_York")
    assert s==utc("2027-03-21T06:30:00")
    # Fall-back 01:30 occurs twice; pick the earlier, never the second.
    s=scheduler.next_weekly(utc("2027-11-06T00:00:00"),[6],"01:30","America/New_York")
    assert s==utc("2027-11-07T05:30:00")
    assert scheduler.next_weekly(s,[6],"01:30","America/New_York")==utc("2027-11-14T06:30:00")

@pytest.mark.parametrize("days,wall,zone", [([], "12:00","UTC"),([True],"12:00","UTC"),([7],"12:00","UTC"),([1,1],"12:00","UTC"),([1],"24:00","UTC"),([1],"12:00","../UTC"),([1],"12:00","Not/AZone"),([1],"12:00","localtime"),([1],"12:00","right/UTC")])
def test_bad_definition(days,wall,zone):
    with pytest.raises(ValueError):
        scheduler.next_weekly(utc("2027-01-01T00:00:00"),days,wall,zone)

def test_weekly_elapsed_window_across_dst_and_reopen(tmp_path):
    path=tmp_path/"recurring.sqlite"
    now=utc("2027-03-13T00:00:00")
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE channels(id TEXT PRIMARY KEY, desired INT)")
        db.execute("INSERT INTO channels VALUES('test',0)")
        scheduler.init(db)
        scheduler.save_weekly(db,"test",[6],"01:30","America/New_York",120,now)
        expected=utc("2027-03-14T06:30:00")
        assert scheduler.get(db,"test")["start_at"]==expected
        assert scheduler.get(db,"test")["end_at"]==expected+7200
        scheduler.tick(db,expected+10)
    with sqlite3.connect(path) as db:
        scheduler.init(db)
        scheduler.tick(db,expected+3600)
        assert scheduler.get(db,"test")["status"]=="active"
        assert db.execute("SELECT desired FROM channels").fetchone()[0]==1
        scheduler.tick(db,expected+7200)
        assert db.execute("SELECT desired FROM channels").fetchone()[0]==0
        next_start=utc("2027-03-21T05:30:00")
        assert scheduler.get(db,"test")["start_at"]==next_start
        # Downtime spanning several whole weeks must not replay old windows.
        scheduler.tick(db,next_start+22*86400)
        assert scheduler.get(db,"test")["start_at"]==utc("2027-04-18T05:30:00")
        assert db.execute("SELECT desired FROM channels").fetchone()[0]==0
