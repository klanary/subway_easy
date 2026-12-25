"""하루치 출발 시각과 시간대별 수집 횟수를 담는 작은 파생 DB(`ml_data/points.sqlite`).

수집 DB(하루 약 130MB)를 여러 날 한꺼번에 읽으면 VM 메모리(836MB)가 모자란다.
그래서 밤마다 전날 하루치만 호선 하나씩 읽어 "역마다 출발 시각 하나"로 줄여 여기 넣고,
변경 판단과 B1은 이 파일만 읽는다.

출발 시각은 수집 DB에서 다시 만들 수 있지만, 수집 횟수(coverage)는 raw 응답이 지워지는
14일 뒤에는 다시 만들 수 없다. 이 파일을 지우면 그보다 오래된 날의 수집 횟수는 "모름"이 된다.
그래서 `ml.backup`이 이 파일도 백업한다.
"""

import json
import sqlite3
import statistics
import zlib
from collections import defaultdict
from collections.abc import Sequence, Set
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from ml.b1 import Departure, departure_points
from ml.dataset import _open_ro, distinct, event_lines
from ml.parse import CODE_OK, service_day_bounds
from ml.passes import PASS_LINES, load_runs, raw_rows
from ml.scopes import band_of

_SCHEMA = """
CREATE TABLE IF NOT EXISTS departures(
  service_date TEXT NOT NULL, day_type INTEGER NOT NULL, line TEXT NOT NULL,
  direction INTEGER NOT NULL, statn_id TEXT NOT NULL, train_no TEXT NOT NULL,
  secs INTEGER NOT NULL, estimated INTEGER NOT NULL, dest_name TEXT, express INTEGER NOT NULL,
  PRIMARY KEY(line, day_type, service_date, direction, statn_id, train_no)
);
CREATE INDEX IF NOT EXISTS departures_day ON departures(service_date);
CREATE TABLE IF NOT EXISTS coverage(
  service_date TEXT NOT NULL, line TEXT NOT NULL, band INTEGER NOT NULL, n_ok INTEGER NOT NULL,
  PRIMARY KEY(service_date, line, band)
);
"""


# 위치 API는 노선 일부·전체가 잠깐 빠진다
# (2026-11-18 6호선 07:02~07:12 INFO-200, 관리자: 원천 연계 누락).
# 그 시간대 중앙값의 절반 미만인 응답은 정상으로 세지 않고, 연달아 이만큼 빠지면(30초 간격 3분)
# 그 시간대는 판단하지 않도록 0으로 둔다.
PARTIAL_RATIO = 0.5
HOLE_SNAPSHOTS = 6
DAY_TYPES = (1, 2, 3)  # 평일, 토요일, 휴일


def _train_count(body: bytes) -> int:
    try:
        rows = json.loads(zlib.decompress(body)).get("realtimePositionList")
    except (zlib.error, ValueError, AttributeError):
        return 0
    return len(rows) if isinstance(rows, list) else 0


def _ok_in_band(snaps: list[tuple[str, int]]) -> int:
    ok_counts = [n for code, n in snaps if code == CODE_OK]
    median = statistics.median(ok_counts) if ok_counts else 0
    good = [code == CODE_OK and n >= median * PARTIAL_RATIO for code, n in snaps]
    run = longest = 0
    for g in good:
        run = 0 if g else run + 1
        longest = max(longest, run)
    return 0 if longest >= HOLE_SNAPSHOTS else sum(good)


def _count_ok(db_path: str | Path, day: date) -> dict[str, dict[int, int]]:
    """그 운행일의 호선 → 시간대별 정상 응답 수. raw가 한 줄도 없는 호선은 빠진다(모름).

    원본은 호선이 섞여 쌓이고 색인은 받은 시각뿐이라, 호선마다 물으면 하루치를 호선 수만큼 읽는다.
    """
    midnight, start, end = service_day_bounds(day)
    snaps: dict[str, dict[int, list[tuple[str, int]]]] = defaultdict(lambda: defaultdict(list))
    with closing(_open_ro(db_path)) as con:
        for line, received_at, code, body in con.execute(
            "SELECT line, received_at, code, body FROM raw_snapshots"
            " WHERE received_at >= ? AND received_at < ? ORDER BY received_at",
            (start.isoformat(timespec="seconds"), end.isoformat(timespec="seconds")),
        ):
            band = band_of((datetime.fromisoformat(received_at) - midnight).total_seconds())
            snaps[line][band].append((code, _train_count(body) if code == CODE_OK else 0))
    return {
        line: {band: _ok_in_band(seen) for band, seen in bands.items()}
        for line, bands in snaps.items()
    }


class PointStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._con = sqlite3.connect(self.path, timeout=30)
        self._con.executescript(_SCHEMA)
        self._con.commit()

    def extract_day(
        self, db_path: str | Path, day: date, *, lines: Sequence[str] | None = None
    ) -> int:
        """수집 DB에서 그 운행일의 출발 시각과 수집 횟수를 뽑아 넣는다. 넣은 출발 수.

        호선 하나씩 읽는다. 같은 날을 다시 돌리면 그 (날짜, 호선)을 지우고 다시 넣는다.
        신분당선(`PASS_LINES`)은 원본 응답에서 운행을 나누므로, 원본이 지워진 날은 건드리지 않는다.
        """
        if lines is None:
            lines = event_lines(db_path, day)
        counts = _count_ok(db_path, day)
        total = 0
        for line in lines:
            if line in PASS_LINES and raw_rows(db_path, line, day) == 0:
                continue  # 원본이 없으면 이미 뽑아 둔 출발과 수집 횟수를 그대로 둔다
            points = departure_points(load_runs(db_path, line=line, date_from=day, date_to=day))
            self._con.execute(
                "DELETE FROM departures WHERE service_date = ? AND line = ?",
                (day.isoformat(), line),
            )
            # 출발을 나중에 넣는다: 그 사이에 꺼지면 출발이 없는 호선이라 다음 밤에 다시 뽑는다
            if line in counts:
                self.set_coverage(line, day, counts[line])
            self.put(points)
            total += len(points)
        return total

    def put(self, points: Sequence[Departure]) -> None:
        """출발 시각을 넣는다(같은 키는 바꾼다)."""
        self._con.executemany(
            "INSERT OR REPLACE INTO departures VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    p.service_date.isoformat(),
                    p.day_type,
                    p.line,
                    p.direction,
                    p.statn_id,
                    p.train_no,
                    p.secs,
                    int(p.estimated),
                    p.dest_name,
                    p.express,
                )  # fmt: skip
                for p in points
            ],
        )
        self._con.commit()

    def set_coverage(self, line: str, day: date, counts: dict[int, int]) -> None:
        self._con.execute(
            "DELETE FROM coverage WHERE service_date = ? AND line = ?", (day.isoformat(), line)
        )
        self._con.executemany(
            "INSERT INTO coverage VALUES (?, ?, ?, ?)",
            [(day.isoformat(), line, band, n) for band, n in counts.items()],
        )
        self._con.commit()

    def coverage(self, line: str, day: date) -> dict[int, int] | None:
        """시간대 → 정상 응답 수. 그 날 그 호선의 기록이 없으면 None(모름)."""
        rows = self._con.execute(
            "SELECT band, n_ok FROM coverage WHERE service_date = ? AND line = ?",
            (day.isoformat(), line),
        ).fetchall()
        if not rows:
            return None
        return {band: n for band, n in rows if n > 0}

    def points(self, line: str, day_type: int, dates: Sequence[date]) -> list[Departure]:
        out: list[Departure] = []
        for day in dates:
            rows = self._con.execute(
                "SELECT direction, statn_id, train_no, secs, estimated, dest_name, express"
                " FROM departures"
                " WHERE line = ? AND day_type = ? AND service_date = ?",
                (line, day_type, day.isoformat()),
            )
            out.extend(
                Departure(day, day_type, line, dr, st, tn, secs, bool(est), dest, exp)
                for dr, st, tn, secs, est, dest, exp in rows
            )
        return out

    def dates(self, line: str, day_type: int, *, upto: date, n: int | None = None) -> list[date]:
        """출발이 있는 날짜 가운데 `upto` 이하 최근 n개(오름차순). n이 없으면 모두."""
        where = "line = ? AND day_type = ? AND service_date <= ?"
        params = (line, day_type, upto.isoformat())
        days = distinct(self._con, "departures", "service_date", where, params)
        return [date.fromisoformat(day) for day in (days if n is None else days[-n:])]

    def lines(self, day: date) -> list[tuple[str, int]]:
        """그 날 출발이 있는 (호선, 요일 구분)."""
        return [
            (line, day_type)
            for line in self.all_lines()
            for day_type in DAY_TYPES
            if self._con.execute(
                "SELECT 1 FROM departures"
                " WHERE line = ? AND day_type = ? AND service_date = ? LIMIT 1",
                (line, day_type, day.isoformat()),
            ).fetchone()
        ]

    def has_day(self, day: date) -> bool:
        row = self._con.execute(
            "SELECT 1 FROM departures WHERE service_date = ? LIMIT 1", (day.isoformat(),)
        ).fetchone()
        return row is not None

    def last_day(self, upto: date) -> date | None:
        """`upto`까지 가운데 자료가 있는 마지막 날."""
        (day,) = self._con.execute(
            "SELECT MAX(service_date) FROM departures WHERE service_date <= ?", (upto.isoformat(),)
        ).fetchone()
        return date.fromisoformat(day) if day else None

    def all_lines(self) -> list[str]:
        """기록이 있는 호선, 이름순."""
        return distinct(self._con, "departures", "line")

    def keep_only(self, line: str, days: Set[date]) -> int:
        """그 호선에서 `days` 밖의 출발과 수집 횟수를 지운다. 지운 출발 수."""
        stored = self._con.execute(
            "SELECT service_date FROM departures WHERE line = ?"
            " UNION SELECT service_date FROM coverage WHERE line = ?",
            (line, line),
        ).fetchall()
        removed = 0
        for (day,) in stored:
            if date.fromisoformat(day) in days:
                continue
            removed += self._con.execute(
                "DELETE FROM departures WHERE line = ? AND service_date = ?", (line, day)
            ).rowcount
            self._con.execute(
                "DELETE FROM coverage WHERE line = ? AND service_date = ?", (line, day)
            )
        self._con.commit()
        return removed

    def prune(self, before: date) -> int:
        """`before`보다 앞선 날을 지운다. 지운 출발 수."""
        cur = self._con.execute(
            "DELETE FROM departures WHERE service_date < ?", (before.isoformat(),)
        )
        self._con.execute("DELETE FROM coverage WHERE service_date < ?", (before.isoformat(),))
        self._con.commit()
        return cur.rowcount

    def close(self) -> None:
        if self._con is not None:
            self._con.commit()
            self._con.close()
            self._con = None
