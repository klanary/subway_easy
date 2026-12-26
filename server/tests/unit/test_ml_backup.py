import gzip
import sqlite3
from datetime import date, datetime, timedelta

import pytest

import ml.backup as backup
from app.core.clock import KST
from ml.backup import KEEP_DAYS, archive_day, day_file, main, prune_days, restore, stored_days
from ml.nightly import CATCH_UP_DAYS
from ml.points import PointStore
from ml.store import Store
from tests.ml_helpers import cover, timetable, write_db
from tests.unit.test_ml_store import _event

FIRST = date(2026, 11, 1)
LAST = date(2026, 11, 20)  # 이 날까지 스무 날
NOW = datetime(2026, 11, 21, 2, 10, tzinfo=KST)
TABLES = ("events", "raw_snapshots", "station_map", "key_usage")


def _at(day: date, hour: int) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=KST)


def _db(tmp_path, first=FIRST, last=LAST):
    """날마다 이벤트 둘, 원본 둘(낮, 그리고 운행일로는 같은 날인 다음 날 00시)."""
    path = tmp_path / "c.sqlite"
    store = Store(path)
    store.map_station("5호선", "1005000511", "왕십리", None, first)
    day = first
    while day <= last:
        events = [_event(service_date=day, event_at=_at(day, 12), status=s) for s in (1, 2)]
        store.upsert_events(events, {}, _at(day, 12))
        store.add_snapshot("5호선", _at(day, 12), "INFO-000", f"낮 {day}")
        store.add_snapshot("5호선", _at(day + timedelta(days=1), 0), "INFO-000", f"밤 {day}")
        store.record_call(day, "position", error=False)
        day += timedelta(days=1)
    store.close()
    return path


def _rows(path, table: str, where: str = "1") -> list[tuple]:
    con = sqlite3.connect(path)
    try:
        return sorted(con.execute(f"SELECT * FROM {table} WHERE {where}").fetchall(), key=repr)
    finally:
        con.close()


def _run(sql: str, path, *params) -> None:
    con = sqlite3.connect(path)
    con.execute(sql, params)
    con.commit()
    con.close()


def _unpack(path, tmp_path):
    out = tmp_path / "unpacked.sqlite"
    out.write_bytes(gzip.decompress(path.read_bytes()))
    return out


def test_a_day_file_holds_only_that_service_day(tmp_path):
    db = _db(tmp_path)
    out = archive_day(db, tmp_path / "b", LAST)
    assert out == day_file(tmp_path / "b", LAST) and out.name == "day-20261120.sqlite.gz"
    assert [p.name for p in out.parent.iterdir()] == [out.name]  # 임시 파일 없음
    plain = _unpack(out, tmp_path)
    assert _rows(plain, "events") == _rows(db, "events", "service_date = '2026-11-20'")
    # 자정 넘은 원본도 그 운행일에 든다
    assert [r[2][:13] for r in _rows(plain, "raw_snapshots")] == ["2026-11-20T12", "2026-11-21T00"]
    assert len(_rows(plain, "station_map")) == 1


def test_archiving_works_while_the_collector_holds_the_db_open(tmp_path):
    db = _db(tmp_path)
    writer = Store(db)
    writer.upsert_events([_event(service_date=LAST, train_no="9999")], {}, NOW)  # 커밋 전
    out = archive_day(db, tmp_path / "b", LAST)
    writer.close()
    assert len(_rows(_unpack(out, tmp_path), "events")) == 2


def test_main_archives_every_finished_day_and_keeps_only_recent_days_in_the_db(tmp_path):
    db = _db(tmp_path, last=LAST + timedelta(days=1))  # 11-21은 아직 도는 날
    out = tmp_path / "b"
    assert main(["--db", str(db), "--out", str(out)], now=NOW) == 0
    names = sorted(p.name for p in out.iterdir())
    assert (len(names), names[0], names[-1]) == (
        20,
        "day-20261101.sqlite.gz",
        "day-20261120.sqlite.gz",
    )
    days = stored_days(db)
    assert (days[0], days[-1]) == (date(2026, 11, 7), date(2026, 11, 21))  # 14일 + 도는 날
    assert _rows(db, "raw_snapshots", "received_at < '2026-11-07T01'") == []
    assert len(_rows(db, "raw_snapshots")) == 30
    assert len(_rows(db, "key_usage")) == 21  # 작은 표는 지우지 않는다


def test_the_running_service_day_is_not_archived_just_after_midnight(tmp_path):
    db, out = _db(tmp_path), tmp_path / "b"
    assert (
        main(["--db", str(db), "--out", str(out)], now=datetime(2026, 11, 21, 0, 30, tzinfo=KST))
        == 0
    )
    assert not day_file(out, LAST).exists()
    assert day_file(out, LAST - timedelta(days=1)).exists()


def test_a_second_run_does_not_rewrite_files(tmp_path):
    db, out = _db(tmp_path), tmp_path / "b"
    args = ["--db", str(db), "--out", str(out)]
    main(args, now=NOW)
    before = {p.name: p.stat().st_mtime_ns for p in out.iterdir()}
    assert main(args, now=NOW) == 0
    assert {p.name: p.stat().st_mtime_ns for p in out.iterdir()} == before


def test_nightly_can_still_catch_up():
    assert KEEP_DAYS >= CATCH_UP_DAYS


def test_a_day_without_a_file_is_not_deleted(tmp_path):
    db = _db(tmp_path)
    before = _rows(db, "events")
    removed, problems = prune_days(db, tmp_path / "b", LAST)
    assert removed == [] and len(problems) == 19
    assert _rows(db, "events") == before


def test_a_broken_file_is_made_again_before_deleting(tmp_path):
    db, out = _db(tmp_path), tmp_path / "b"
    path = archive_day(db, out, FIRST)
    whole = _rows(_unpack(path, tmp_path), "events")
    path.write_bytes(path.read_bytes()[:200])  # 잘린 파일
    removed, problems = prune_days(db, out, FIRST + timedelta(days=1))
    assert (removed, problems) == ([FIRST], [])
    assert _rows(_unpack(path, tmp_path), "events") == whole
    assert FIRST not in stored_days(db)


def test_a_row_changed_after_archiving_reaches_the_file_before_deleting(tmp_path):
    db, out = _db(tmp_path), tmp_path / "b"
    path = archive_day(db, out, FIRST)
    _run("UPDATE events SET station_id = 'ST-1'", db)  # 역을 나중에 이음
    assert prune_days(db, out, FIRST + timedelta(days=1)) == ([FIRST], [])
    assert {r[5] for r in _rows(_unpack(path, tmp_path), "events")} == {"ST-1"}


def test_a_fuller_file_is_never_replaced_by_a_half_deleted_day(tmp_path):
    db, out = _db(tmp_path), tmp_path / "b"
    path = archive_day(db, out, FIRST)
    kept = path.read_bytes()
    _run("DELETE FROM events WHERE service_date = ? AND status = 1", db, FIRST.isoformat())
    _run("UPDATE events SET station_id = 'ST-1'", db)
    removed, problems = prune_days(db, out, FIRST + timedelta(days=1))
    assert removed == [] and len(problems) == 1
    assert path.read_bytes() == kept


def test_an_interrupted_deletion_finishes_next_time(tmp_path):
    db, out = _db(tmp_path), tmp_path / "b"
    archive_day(db, out, FIRST)
    _run("DELETE FROM events WHERE service_date = ? AND status = 1", db, FIRST.isoformat())
    assert prune_days(db, out, FIRST + timedelta(days=1)) == ([FIRST], [])


def test_deleting_does_not_leave_a_big_wal_while_the_collector_is_running(tmp_path):
    db, out = _db(tmp_path), tmp_path / "b"
    archive_day(db, out, FIRST)
    collector = Store(db)  # 연결이 남아 있으면 SQLite가 WAL 파일을 스스로 지우지 않는다
    try:
        assert prune_days(db, out, FIRST + timedelta(days=1)) == ([FIRST], [])
        assert (tmp_path / "c.sqlite-wal").stat().st_size == 0
    finally:
        collector.close()


def test_failed_archiving_leaves_no_file_and_deletes_nothing(tmp_path, monkeypatch):
    db, out = _db(tmp_path), tmp_path / "b"

    def full(*args, **kwargs):
        raise OSError("No space left on device")

    monkeypatch.setattr(backup.shutil, "copyfileobj", full)
    before = _rows(db, "events")
    assert main(["--db", str(db), "--out", str(out)], now=NOW) == 1
    assert list(out.iterdir()) == []
    assert _rows(db, "events") == before


def test_old_full_backups_are_left_alone(tmp_path):
    db, out = _db(tmp_path), tmp_path / "b"
    out.mkdir()
    old = out / "collector-20261101.sqlite.gz"
    old.write_bytes(b"x")
    assert main(["--db", str(db), "--out", str(out)], now=NOW) == 0
    assert old.read_bytes() == b"x"


def test_restoring_gives_back_the_original_db(tmp_path):
    db, out = _db(tmp_path), tmp_path / "b"
    before = {t: _rows(db, t) for t in TABLES}
    main(["--db", str(db), "--out", str(out)], now=NOW)
    target = tmp_path / "restored.sqlite"
    assert main(["--out", str(out), "--restore", str(target)]) == 0
    assert {t: _rows(target, t) for t in TABLES} == before


def test_restoring_applies_station_links_made_after_the_day_was_archived(tmp_path):
    db, out = _db(tmp_path), tmp_path / "b"
    main(["--db", str(db), "--out", str(out)], now=NOW)
    store = Store(db)
    store.map_station("5호선", _event().statn_id, "나중", None, LAST)
    store.set_station("5호선", _event().statn_id, "ST-9")
    store.close()
    archive_day(db, out, LAST)
    restore(out, tmp_path / "r.sqlite")
    assert {r[5] for r in _rows(tmp_path / "r.sqlite", "events")} == {"ST-9"}


def test_restore_refuses_to_overwrite(tmp_path):
    db, out = _db(tmp_path), tmp_path / "b"
    archive_day(db, out, LAST)
    with pytest.raises(FileExistsError):
        restore(out, db)


def test_main_without_db_fails_clearly(tmp_path):
    assert main(["--db", str(tmp_path / "없음.sqlite"), "--out", str(tmp_path / "b")]) == 2


# ---- 줄인 출발 기록(points.sqlite) ------------------------------------------------

POINT_TABLES = ("departures", "coverage")


def _points(tmp_path, days):
    """날마다 7호선 열차 두 대의 출발과 수집 횟수."""
    trains = {"100": 8 * 3600, "101": 8 * 3600 + 600}
    db = write_db(tmp_path / "source.sqlite", timetable(days, trains))
    path = tmp_path / "points.sqlite"
    store = PointStore(path)
    for day in days:
        store.extract_day(db, day)
        cover(store, [day])
    store.close()
    return path


def _with_points(tmp_path, days):
    db, points, out = _db(tmp_path), _points(tmp_path, days), tmp_path / "b"
    return points, out, ["--db", str(db), "--out", str(out)]


def test_departure_records_are_archived_by_day_and_restored(tmp_path):
    days = [LAST - timedelta(days=i) for i in range(20)]  # 수집 DB에서 지워지는 날까지
    points, out, args = _with_points(tmp_path, days)
    before = {t: _rows(points, t) for t in POINT_TABLES}
    assert all(before.values())
    assert main(args, now=NOW) == 0
    assert len(list(out.glob("points-*.sqlite.gz"))) == 20
    assert {t: _rows(points, t) for t in POINT_TABLES} == before  # 원본은 지우지 않는다
    target = tmp_path / "restored-points.sqlite"
    assert main(["--out", str(out), "--restore-points", str(target)]) == 0
    assert {t: _rows(target, t) for t in POINT_TABLES} == before


def test_departure_files_do_not_mix_into_the_collector_restore(tmp_path):
    _, out, args = _with_points(tmp_path, [LAST])
    main(args, now=NOW)
    target = tmp_path / "restored.sqlite"
    assert main(["--out", str(out), "--restore", str(target)]) == 0
    assert len(_rows(target, "events")) == 40


def test_a_line_extracted_later_reaches_the_departure_file(tmp_path):
    points, out, args = _with_points(tmp_path, [LAST - timedelta(days=1), LAST])
    main(args, now=NOW)
    kept = day_file(out, LAST - timedelta(days=1), "points")
    untouched = kept.stat().st_mtime_ns
    _run("INSERT INTO coverage VALUES (?, '5호선', 8, 120)", points, LAST.isoformat())
    assert main(args, now=NOW) == 0
    plain = _unpack(day_file(out, LAST, "points"), tmp_path)
    assert ("2026-11-20", "5호선", 8, 120) in _rows(plain, "coverage")
    assert kept.stat().st_mtime_ns == untouched


def test_a_departure_file_keeps_rows_the_store_has_lost(tmp_path):
    points, out, args = _with_points(tmp_path, [LAST])
    main(args, now=NOW)
    path = day_file(out, LAST, "points")
    kept = path.read_bytes()
    _run("DELETE FROM departures WHERE train_no = '100'", points)
    _run("UPDATE departures SET secs = secs + 1", points)
    assert main(args, now=NOW) == 1
    assert path.read_bytes() == kept


def test_backup_works_before_the_first_departure_record(tmp_path):
    db = _db(tmp_path)
    assert main(["--db", str(db), "--out", str(tmp_path / "b")], now=NOW) == 0
    assert not (tmp_path / "points.sqlite").exists()
