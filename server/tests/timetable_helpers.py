"""한 역의 출발을 운행표에 넣는 시험 도우미."""

from datetime import date

from app.services.trips import DayTrips, Pattern, TripsData

NEXT = "다음 정차"  # 출발만 보는 시험이라 다음 정차는 이름뿐이다


def secs(hms: str) -> int:
    h, m, s = (int(x) for x in hms.split(":"))
    return h * 3600 + m * 60 + s


def add_departures(services, station, line, direction, rows, *, days=(1, 2, 3), source=0) -> None:
    """`rows`는 (출발 "HH:MM:SS", 행선지, 열차 번호). 이미 든 운행은 그대로 두고 더한다."""
    old = services.measured.current_trips()
    names = list(old._empty._stations) if old else []
    names += [n for n in (station, NEXT) if n not in names]
    stops = (names.index(station), names.index(NEXT))
    trips = [
        [no, 0, dest, source, 0, [secs(at), secs(at), secs(at) + 60, secs(at) + 60]]
        for at, dest, no in sorted(rows)
    ]
    built = {}
    for day in (1, 2, 3):
        patterns = list(old.day(day).patterns) if old else []
        if day in days and trips:
            patterns.append(Pattern(line, direction, stops, trips))
        built[day] = DayTrips(names, patterns)
    services.measured.replace_trips(TripsData(old.built_on if old else date.today(), built, names))
