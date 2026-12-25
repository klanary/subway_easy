"""수집 DB와 줄인 출발 기록을 매일 백업한다. 지난 운행일마다 파일 하나씩이다.

`day-YYYYMMDD.sqlite.gz`는 수집 DB(`collector.sqlite`), `points-YYYYMMDD.sqlite.gz`는 줄인 출발
기록(`points.sqlite`)의 하루치다.

사용법 (server/에서, 수집기가 쉬는 새벽에):
    python -m ml.backup                      # 끝난 날을 파일로 만들고, DB에는 최근 14일만 남긴다
    python -m ml.backup --restore 새.sqlite  # 하루치 파일을 모아 수집 DB 하나로 되살린다
    python -m ml.backup --restore-points 새.sqlite  # 줄인 출발 기록을 되살린다

DB에서 지운 날은 하루치 파일이 유일한 사본이다. 그래서 지우기 직전에 파일을 풀어 DB와 줄마다
견주고, 다르면 지우지 않는다. 하루치 파일은 이 스크립트가 지우지 않는다.
수집기가 DB를 열고 있어도 된다(WAL). 지운 자리는 새 기록이 다시 쓰므로 DB 파일은 줄지 않고
더 커지지만 않는다. 줄이려면 수집기를 멈추고 VACUUM을 한 번 돌린다.
"""

import argparse
import gzip
import shutil
import sqlite3
import sys
import zlib
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

from app.core.clock import KST
from ml.alerts import run_with_alert
from ml.dataset import _open_ro
from ml.parse import SERVICE_DAY_START_HOUR, service_date, service_day_bounds

KEEP_DAYS = 14  # 밤 작업이 따라잡는 날 수(nightly.CATCH_UP_DAYS)보다 짧으면 안 된다
DELETE_CHUNK = 20_000  # 한 번에 지우는 줄 수. 수집기가 쓰기를 오래 기다리지 않게 나눈다
COLLECTOR, POINTS = "day", "points"  # 파일 이름의 앞부분이자 어느 DB의 하루치인지
_SERVICE_DATE = "service_date = ?"
_RAW = "received_at >= ? AND received_at < ?"


def day_file(out_dir: str | Path, day: date, kind: str = COLLECTOR) -> Path:
    return Path(out_dir) / f"{kind}-{day:%Y%m%d}.sqlite.gz"


def _params(day: date, kind: str = COLLECTOR) -> dict[str, tuple[str, tuple[str, ...]]]:
    """표마다 그 운행일의 줄을 고르는 조건."""
    if kind == POINTS:
        return dict.fromkeys(("departures", "coverage"), (_SERVICE_DATE, (day.isoformat(),)))
    _, start, end = service_day_bounds(day)
    raw = (start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds"))
    return {"events": (_SERVICE_DATE, (day.isoformat(),)), "raw_snapshots": (_RAW, raw)}


def stored_days(db_path: str | Path) -> list[date]:
    """이벤트나 원본이 있는 운행일, 오름차순. 색인에서 다음 날로 건너뛰며 찾는다."""
    days: set[date] = set()
    with closing(_open_ro(db_path)) as con:
        last = ""
        while True:
            (text,) = con.execute(
                "SELECT MIN(service_date) FROM events WHERE service_date > ?", (last,)
            ).fetchone()
            if text is None:
                break
            days.add(date.fromisoformat(text))
            last = text
        after = ""
        while True:
            (text,) = con.execute(
                "SELECT MIN(received_at) FROM raw_snapshots WHERE received_at >= ?", (after,)
            ).fetchone()
            if text is None:
                break
            at = datetime.fromisoformat(text) - timedelta(hours=SERVICE_DAY_START_HOUR)
            days.add(at.date())
            after = service_day_bounds(at.date())[2].isoformat(timespec="seconds")
    return sorted(days)


def _attach(con: sqlite3.Connection, path: Path, name: str) -> None:
    con.execute(f"ATTACH DATABASE ? AS {name}", (f"file:{path.as_posix()}?mode=ro",))


def _create_tables(con: sqlite3.Connection, source: str) -> list[str]:
    """`source`의 표와 색인을 그대로 만든다. 표 이름들."""
    rows = con.execute(
        f"SELECT type, name, sql FROM {source}.sqlite_master"
        " WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY type DESC"
    ).fetchall()
    for _, _, sql in rows:
        con.execute(sql)
    return [name for kind, name, _ in rows if kind == "table"]


def _unpack(packed: Path, plain: Path) -> None:
    with gzip.open(packed, "rb") as src, open(plain, "wb") as dst:
        shutil.copyfileobj(src, dst)


def _compare(db_path: Path, packed: Path, day: date, kind: str) -> tuple[int, int]:
    """(파일에 없거나 파일과 다른 DB의 줄 수, 파일에만 있는 줄 수). 못 읽는 파일은 예외."""
    plain = packed.with_name(f".check-{day:%Y%m%d}.tmp")
    missing = extra = 0
    try:
        _unpack(packed, plain)
        with closing(sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)) as con:
            _attach(con, plain, "f")
            for table, (where, params) in _params(day, kind).items():
                info = con.execute(f"PRAGMA f.table_info({table})").fetchall()
                columns = [c[1] for c in info]
                keys = [c[1] for c in info if c[5]]
                same = " AND ".join(f"x.{c} IS d.{c}" for c in columns)
                same_key = " AND ".join(f"x.{c} = d.{c}" for c in keys)
                missing += con.execute(
                    f"SELECT COUNT(*) FROM main.{table} d WHERE {where} AND NOT EXISTS"
                    f" (SELECT 1 FROM f.{table} x WHERE {same_key} AND {same})",
                    params,
                ).fetchone()[0]
                extra += con.execute(
                    f"SELECT COUNT(*) FROM f.{table} d WHERE NOT EXISTS"
                    f" (SELECT 1 FROM main.{table} x WHERE {same_key})"
                ).fetchone()[0]
    finally:
        plain.unlink(missing_ok=True)
    return missing, extra


def archive_day(db_path: str | Path, out_dir: str | Path, day: date, kind: str = COLLECTOR) -> Path:
    """그 운행일의 줄과 작은 표 전체를 파일 하나로 만든다. DB와 같을 때만 남긴다."""
    db_path, out_dir = Path(db_path), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = day_file(out_dir, day, kind)
    plain = out_dir / f".day-{day:%Y%m%d}.sqlite.tmp"
    packed = out_dir / f".day-{day:%Y%m%d}.gz.tmp"
    plain.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(f"file:{plain.as_posix()}?mode=rwc", uri=True)) as con:
            _attach(con, db_path, "db")
            chosen = _params(day, kind)
            for table in _create_tables(con, "db"):
                where, params = chosen.get(table, ("1", ()))
                con.execute(
                    f"INSERT INTO main.{table} SELECT * FROM db.{table} WHERE {where}", params
                )
            con.commit()
        with open(plain, "rb") as src, gzip.open(packed, "wb", compresslevel=6) as dst:
            shutil.copyfileobj(src, dst)
        plain.unlink()
        if _compare(db_path, packed, day, kind) != (0, 0):
            raise OSError(f"{target.name}: 만든 파일이 DB와 다릅니다")
        packed.replace(target)  # 견준 뒤에 이름을 바꿔, 쓰다 만 파일이 백업으로 보이지 않게 한다
    finally:
        plain.unlink(missing_ok=True)
        packed.unlink(missing_ok=True)
    return target


def _delete_day(con: sqlite3.Connection, day: date) -> None:
    for table, (where, params) in _params(day).items():
        while con.execute(
            f"DELETE FROM {table} WHERE rowid IN"
            f" (SELECT rowid FROM {table} WHERE {where} LIMIT {DELETE_CHUNK})",
            params,
        ).rowcount:
            con.commit()
        con.commit()


def _refresh(db_path: Path, out_dir: Path, day: date, kind: str = COLLECTOR) -> str | None:
    """파일이 DB의 그날을 모두 담고 있으면 None, 아니면 까닭. 깨졌거나 옛것이면 다시 만든다."""
    path = day_file(out_dir, day, kind)
    if not path.is_file():
        return "파일이 없습니다"
    try:
        missing, extra = _compare(db_path, path, day, kind)
    except (OSError, EOFError, zlib.error, sqlite3.DatabaseError):
        missing, extra = 1, 0  # 읽지 못하는 파일
    if missing and extra:
        # DB에서 일부가 지워진 날이다. 다시 만들면 파일에만 남은 줄을 잃는다.
        return f"DB와 {missing}줄 다르고 파일에만 {extra}줄이 있습니다"
    if missing:
        try:
            archive_day(db_path, out_dir, day, kind)
        except (OSError, sqlite3.Error) as e:
            return f"다시 만들지 못했습니다: {e}"
    return None


def prune_days(
    db_path: str | Path, out_dir: str | Path, before: date
) -> tuple[list[date], list[str]]:
    """`before` 앞의 운행일을 DB에서 지운다. (지운 날, 지우지 못한 날과 까닭)."""
    db_path, out_dir = Path(db_path), Path(out_dir)
    removed: list[date] = []
    problems: list[str] = []
    with closing(sqlite3.connect(db_path, timeout=30)) as con:
        for day in stored_days(db_path):
            if day >= before:
                break
            reason = _refresh(db_path, out_dir, day)
            if reason is not None:
                problems.append(f"{day.isoformat()}: {reason}")
                continue
            _delete_day(con, day)
            # 많이 지우면 WAL 파일이 크게 자란 채로 남는다(12-23 VM에서 23일치에 2.3GB).
            # 수집기가 쓰는 중이라 비우지 못해도 괜찮다. 다음 밤에 다시 비운다.
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
            removed.append(day)
    return removed, problems


def back_up_points(
    points_path: str | Path, out_dir: str | Path, *, recent: date
) -> tuple[list[Path], list[str]]:
    """줄인 출발 기록의 하루치 파일. (만든 파일, 만들지 못한 날과 까닭).

    밤 작업은 빠진 호선을 나중에 채우기도 한다. 그래서 `recent`부터는 이미 있는 파일도 견준다.
    """
    points_path, out_dir = Path(points_path), Path(out_dir)
    with closing(_open_ro(points_path)) as con:
        rows = con.execute(
            "SELECT service_date FROM departures UNION SELECT service_date FROM coverage"
        ).fetchall()
    made: list[Path] = []
    problems: list[str] = []
    for day in sorted(date.fromisoformat(text) for (text,) in rows):
        reason = None
        if not day_file(out_dir, day, POINTS).exists():
            try:
                made.append(archive_day(points_path, out_dir, day, POINTS))
            except (OSError, sqlite3.Error) as e:
                reason = f"만들지 못했습니다: {e}"
        elif day >= recent:
            reason = _refresh(points_path, out_dir, day, POINTS)
        if reason is not None:
            problems.append(f"출발 기록 {day.isoformat()}: {reason}")
    return made, problems


def restore(out_dir: str | Path, target: str | Path, kind: str = COLLECTOR) -> int:
    """하루치 파일을 모두 모아 새 DB를 만든다. 모은 날 수."""
    target = Path(target)
    if target.exists():
        raise FileExistsError(target)
    files = sorted(Path(out_dir).glob(f"{kind}-*.sqlite.gz"))
    if not files:
        raise FileNotFoundError(f"하루치 파일이 없습니다: {out_dir}")
    plain = target.with_name(f".{target.name}.day.tmp")
    with closing(sqlite3.connect(f"file:{target.as_posix()}?mode=rwc", uri=True)) as con:
        try:
            for i, path in enumerate(files):
                _unpack(path, plain)
                _attach(con, plain, "f")
                if i == 0:
                    tables = _create_tables(con, "f")
                for table in tables:  # 작은 표는 파일마다 전체가 들어 있어 늦은 것이 남는다
                    con.execute(f"INSERT OR REPLACE INTO main.{table} SELECT * FROM f.{table}")
                con.commit()
                con.execute("DETACH DATABASE f")
        finally:
            plain.unlink(missing_ok=True)
        if kind == COLLECTOR:
            # 파일을 만든 뒤에 이은 역도 반영한다(Store.set_station과 같은 결과).
            con.execute(
                "UPDATE events SET station_id = m.station_id FROM station_map m"
                " WHERE m.line = events.line AND m.statn_id = events.statn_id"
                " AND m.station_id IS NOT NULL AND m.station_id IS NOT events.station_id"
            )
            con.commit()
    return len(files)


def main(argv: list[str] | None = None, *, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description="수집 DB 하루치 백업")
    parser.add_argument("--db", default="ml_data/collector.sqlite")
    parser.add_argument("--points", help="줄인 출발 기록(기본: 수집 DB 옆의 points.sqlite)")
    parser.add_argument("--out", default="ml_data/backups")
    parser.add_argument("--keep-days", type=int, default=KEEP_DAYS, help="DB에 남길 날 수")
    parser.add_argument("--restore", metavar="새 DB", help="하루치 파일을 모아 DB를 되살린다")
    parser.add_argument("--restore-points", metavar="새 DB", help="줄인 출발 기록을 되살린다")
    args = parser.parse_args(argv)
    if args.restore or args.restore_points:
        for target, kind in ((args.restore, COLLECTOR), (args.restore_points, POINTS)):
            if target:
                print(f"{restore(args.out, target, kind)}일을 {target}에 되살렸습니다")
        return 0
    if not Path(args.db).is_file():
        print(f"수집 DB가 없습니다: {args.db}", file=sys.stderr)
        return 2
    today = service_date(now or datetime.now(KST))
    made: list[Path] = []
    problems: list[str] = []
    for day in stored_days(args.db):
        if day >= today or day_file(args.out, day).exists():
            continue
        try:
            made.append(archive_day(args.db, args.out, day))
        except (OSError, sqlite3.Error) as e:
            problems.append(f"{day.isoformat()}: 만들지 못했습니다: {e}")
    recent = today - timedelta(days=args.keep_days)
    removed, kept = prune_days(args.db, args.out, recent)
    problems += kept
    points = Path(args.points or Path(args.db).with_name("points.sqlite"))
    if points.is_file():  # 새 VM에는 첫 밤 작업 전까지 없다
        more, failed = back_up_points(points, args.out, recent=recent)
        made += more
        problems += failed
    size_mb = sum(p.stat().st_size for p in made) / 1_000_000
    print(f"만든 하루치 파일 {len(made)}개({size_mb:.1f}MB), DB에서 지운 날 {len(removed)}일")
    for line in problems:
        print(line, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(
        run_with_alert("매일 백업", "subway-collector-backup", ".env", lambda _notify: main())
    )
